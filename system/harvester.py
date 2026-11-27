import os
import json
import logging

# Harvester specifically designed to convert raw feedback into Cloud-ready JSONL
log = logging.getLogger("cerberus.harvester")

def harvest_training_data():
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    raw_log = os.path.join(base_dir, "cerberus_training_raw.jsonl")
    sft_output = os.path.join(base_dir, "sft_data.jsonl")
    dpo_output = os.path.join(base_dir, "dpo_data.jsonl")

    if not os.path.exists(raw_log):
        print("No raw training data found. Provide feedback using /good or /bad first.")
        return

    sft_count = 0
    dpo_count = 0

    with open(raw_log, "r") as f_in, \
         open(sft_output, "a") as f_sft, \
         open(dpo_output, "a") as f_dpo:
        
        for line in f_in:
            try:
                data = json.loads(line.strip())
                prompt = data.get("prompt", "")
                
                if data.get("feedback") == "good":
                    # Supervised Fine Tuning (SFT) format
                    # Assumes a conversational format compatible with OpenAI / Google Vertex
                    sft_entry = {
                        "messages": [
                            {"role": "system", "content": "You are Genesis, a high-performance autonomous agent."},
                            {"role": "user", "content": prompt},
                            {"role": "assistant", "content": data.get("response", "")}
                        ]
                    }
                    f_sft.write(json.dumps(sft_entry) + "\n")
                    sft_count += 1
                
                elif data.get("feedback") == "bad":
                    # Direct Preference Optimization (DPO) format
                    # Triplet: Prompt, Chosen (user's correction), Rejected (what Genesis actually said)
                    correction = data.get("correction", "")
                    if not correction:
                        # Skip if no correction was provided, as DPO requires a 'Chosen' target
                        continue
                    
                    dpo_entry = {
                        "prompt": [
                            {"role": "system", "content": "You are Genesis, a high-performance autonomous agent."},
                            {"role": "user", "content": prompt}
                        ],
                        "chosen": [
                            {"role": "assistant", "content": correction}
                        ],
                        "rejected": [
                            {"role": "assistant", "content": data.get("rejected", "")}
                        ]
                    }
                    f_dpo.write(json.dumps(dpo_entry) + "\n")
                    dpo_count += 1
                    
            except json.JSONDecodeError:
                print(f"Skipping malformed line: {line.strip()}")

    print(f"Harvest complete. Appended {sft_count} SFT records and {dpo_count} DPO records.")

if __name__ == "__main__":
    harvest_training_data()
