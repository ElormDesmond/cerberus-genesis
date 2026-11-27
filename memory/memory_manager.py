import chromadb
from chromadb.api.types import Documents, Embeddings, EmbeddingFunction
from langchain_google_genai import GoogleGenerativeAIEmbeddings
import os
import time
import logging
import json
from datetime import datetime, timezone
from dotenv import load_dotenv
import uuid

# Load .env by absolute path so keys load regardless of launch directory.
load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"))
log = logging.getLogger("cerberus.memory")


class GeminiEmbeddingFunction(EmbeddingFunction):
    def __init__(self, api_key: str):
        self.embedder = GoogleGenerativeAIEmbeddings(
            model="models/gemini-embedding-001",
            google_api_key=api_key
        )

    def __call__(self, input: Documents) -> Embeddings:
        return self.embedder.embed_documents(input)


class MemoryManager:
    # Calibrated empirically against gemini-embedding-001 under Chroma's
    # default L2 metric: genuinely relevant hits land near ~0.3, while
    # unrelated text sits at ~0.58+. 0.45 cleanly separates the two.
    DEFAULT_MAX_DISTANCE = 0.45

    # Anchor the DB to the project root (one level above the cerberus package)
    # so memory is found no matter which directory Genesis is launched from.
    _PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    DEFAULT_DB_PATH = os.path.join(_PROJECT_ROOT, "cerberus_memory")

    def __init__(self, db_path: str = None):
        if db_path is None:
            db_path = self.DEFAULT_DB_PATH
        self.client = chromadb.PersistentClient(path=db_path)
        google_api_key = os.getenv("GOOGLE_API_KEY")
        self.embedding_fn = GeminiEmbeddingFunction(api_key=google_api_key)

        self._OFFLINE_FILE = os.path.join(db_path, "offline_sync.jsonl")

        # Collection 1: Conversational History (Short-Term context)
        self.history = self._get_or_init_collection("genesis_memories")

        # Collection 2: Core Knowledge (Permanent Facts/Learning)
        self.knowledge = self._get_or_init_collection("genesis_knowledge")

        # Try to sync any offline records
        try:
            self._try_offline_sync()
        except Exception as e:
            log.debug("Offline sync skipped or failed during startup: %s", e)

    def _get_or_init_collection(self, name: str):
        # Use Chroma's default L2 metric (matches the existing DB) so the
        # calibrated relevance threshold holds for old and new collections alike.
        try:
            return self.client.get_or_create_collection(
                name=name,
                embedding_function=self.embedding_fn,
            )
        except Exception as e:
            if "conflict" in str(e).lower():
                self.client.delete_collection(name)
                return self.client.create_collection(
                    name=name,
                    embedding_function=self.embedding_fn,
                )
            raise e

    def _write_offline_record(self, col_name: str, text: str, metadata: dict):
        try:
            os.makedirs(os.path.dirname(self._OFFLINE_FILE), exist_ok=True)
            record = {
                "collection": col_name,
                "text": text,
                "metadata": metadata or {},
                "ts": time.time()
            }
            with open(self._OFFLINE_FILE, "a", encoding="utf-8") as f:
                f.write(json.dumps(record) + "\n")
            log.info(f"Stored {col_name} record to offline sync file.")
        except Exception as e:
            log.error(f"Failed to write offline record: {e}")

    def _try_offline_sync(self):
        if not os.path.exists(self._OFFLINE_FILE):
            return
        
        log.info("Checking for offline memories to sync...")
        remaining_records = []
        sync_count = 0
        
        with open(self._OFFLINE_FILE, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    record = json.loads(line)
                    col_name = record["collection"]
                    text = record["text"]
                    meta = record["metadata"]
                    meta["ts"] = record.get("ts", time.time())
                    
                    if col_name == "history":
                        self.history.add(
                            documents=[text],
                            metadatas=[meta],
                            ids=[str(uuid.uuid4())]
                        )
                    else:
                        self.knowledge.add(
                            documents=[text],
                            metadatas=[meta],
                            ids=[str(uuid.uuid4())]
                        )
                    sync_count += 1
                except Exception as e:
                    # Keep failed sync records for later try
                    remaining_records.append(line)
        
        if sync_count > 0:
            log.info(f"Successfully synced {sync_count} offline records to ChromaDB.")
            if remaining_records:
                with open(self._OFFLINE_FILE, "w", encoding="utf-8") as f:
                    for line in remaining_records:
                        f.write(line + "\n")
            else:
                try:
                    os.remove(self._OFFLINE_FILE)
                except Exception:
                    pass

    def add_history(self, text: str, metadata: dict = None):
        """Adds to the conversational history collection with a recency timestamp."""
        meta = {"source": "interaction"}
        if metadata:
            meta.update(metadata)
        meta["ts"] = time.time()
        meta["iso"] = datetime.now(timezone.utc).isoformat()
        
        try:
            self.history.add(
                documents=[text],
                metadatas=[meta],
                ids=[str(uuid.uuid4())]
            )
        except Exception as e:
            log.warning("Memory store to ChromaDB failed. Falling back to offline local file.")
            self._write_offline_record("history", text, meta)

    def add_knowledge(self, fact: str, topic: str):
        """Adds a permanent distilled fact to the core knowledge collection."""
        meta = {"topic": topic, "type": "fact", "ts": time.time()}
        try:
            self.knowledge.add(
                documents=[fact],
                metadatas=[meta],
                ids=[str(uuid.uuid4())]
            )
        except Exception as e:
            log.warning("Knowledge store to ChromaDB failed. Falling back to offline local file.")
            self._write_offline_record("knowledge", fact, meta)

    def _local_keyword_query(self, collection, query: str, n_results: int, recency: bool = False):
        """Retrieves documents offline using substring and word overlap matching."""
        try:
            # Try getting documents from ChromaDB if it works without embedding call
            docs = []
            metas = []
            try:
                all_data = collection.get(include=["documents", "metadatas"])
                docs = all_data.get("documents", []) or []
                metas = all_data.get("metadatas", []) or []
            except Exception as ex:
                log.debug("Could not read ChromaDB directly offline: %s", ex)
            
            # Read offline records in the sync file
            offline_docs = []
            if os.path.exists(self._OFFLINE_FILE):
                try:
                    with open(self._OFFLINE_FILE, "r", encoding="utf-8") as f:
                        for line in f:
                            line = line.strip()
                            if not line:
                                continue
                            record = json.loads(line)
                            target_col = "genesis_memories" if collection.name == "genesis_memories" else "genesis_knowledge"
                            rec_col = record.get("collection")
                            if (target_col == "genesis_memories" and rec_col == "history") or \
                               (target_col == "genesis_knowledge" and rec_col == "knowledge"):
                                offline_docs.append((record["text"], record.get("metadata", {})))
                except Exception as e:
                    log.warning(f"Failed to read offline sync file: {e}")

            # Simple word overlap scoring
            query_words = set(query.lower().split())
            scored_hits = []
            
            combined_docs = list(zip(docs, metas)) + offline_docs
            
            for doc, meta in combined_docs:
                doc_lower = doc.lower()
                score = sum(1 for w in query_words if w in doc_lower)
                
                # Boost if exact phrase matches
                if query.lower() in doc_lower:
                    score += 5
                
                if score > 0:
                    ts = (meta or {}).get("ts", 0)
                    dummy_dist = max(0.0, 1.0 - (score / (len(query_words) + 5)))
                    scored_hits.append((doc, dummy_dist, ts))
            
            # Sort by score descending (distance ascending)
            scored_hits.sort(key=lambda x: x[1])
            hits = scored_hits[:n_results]
            
            if recency:
                hits.sort(key=lambda h: h[2], reverse=True)
            return hits
        except Exception as ex:
            log.warning("Local keyword query fallback failed: %s", ex)
            return []

    def _query(self, collection, query: str, n_results: int, max_distance: float,
               recency: bool = False):
        """Returns a list of (document, distance, ts) tuples that pass the
        relevance threshold. Fallback to local keyword search when offline."""
        try:
            if collection.count() == 0:
                # Still check offline file if Chroma collection is empty
                if os.path.exists(self._OFFLINE_FILE):
                    return self._local_keyword_query(collection, query, n_results, recency)
                return []
            res = collection.query(
                query_texts=[query],
                n_results=n_results,
                include=["documents", "distances", "metadatas"],
            )
            docs = (res.get("documents") or [[]])[0]
            dists = (res.get("distances") or [[]])[0]
            metas = (res.get("metadatas") or [[]])[0]
        except Exception as e:
            s_err = str(e).lower()
            is_network = any(w in s_err for w in ["connection", "timeout", "dns", "getaddrinfo", "unreachable", "network", "api_key"])
            if is_network or "rate" in s_err or "401" in s_err or "403" in s_err:
                log.info(f"API/Network issue in Chroma query for {collection.name}, falling back to local keyword matching.")
                return self._local_keyword_query(collection, query, n_results, recency)
            log.warning("memory query failed on %s: %s", collection.name, e)
            return []

        if not docs:
            return []

        hits = []
        seen = set()
        for doc, dist, meta in zip(docs, dists, metas):
            if dist is not None and dist > max_distance:
                continue  # relevance gate
            key = doc.strip()
            if key in seen:  # dedup
                continue
            seen.add(key)
            ts = (meta or {}).get("ts", 0)
            hits.append((doc, dist, ts))

        if recency:
            # Bias toward recent memories among the relevant set.
            hits.sort(key=lambda h: h[2], reverse=True)
        return hits

    def recall_all(self, query: str, n_results: int = 3,
                   max_distance: float = None) -> str:
        """Searches both knowledge and history for *relevant* context.
        Returns "" when nothing clears the relevance threshold so the brain
        can honestly say it has no memory of something."""
        # Try to sync any pending records if online now
        try:
            self._try_offline_sync()
        except Exception:
            pass

        if max_distance is None:
            max_distance = self.DEFAULT_MAX_DISTANCE

        context = []
        know = self._query(self.knowledge, query, n_results, max_distance)
        if know:
            facts = " | ".join(d for d, _, _ in know)
            context.append(f"[PERMANENT KNOWLEDGE]: {facts}")

        hist = self._query(self.history, query, n_results, max_distance, recency=True)
        if hist:
            convos = " | ".join(d for d, _, _ in hist)
            context.append(f"[RELEVANT PAST CONVERSATIONS]: {convos}")

        return "\n\n".join(context)

    def stats(self) -> dict:
        """Self-awareness hook: how much does Genesis actually remember?"""
        try:
            return {
                "knowledge_facts": self.knowledge.count(),
                "conversation_memories": self.history.count(),
            }
        except Exception as e:
            return {"error": str(e)}

    def clear_all(self):
        """Wipes both brains."""
        self.client.delete_collection("genesis_memories")
        self.client.delete_collection("genesis_knowledge")
        try:
            if os.path.exists(self._OFFLINE_FILE):
                os.remove(self._OFFLINE_FILE)
        except Exception:
            pass
        self.__init__()

