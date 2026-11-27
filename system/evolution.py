import os
from langchain.tools import tool

BASE_CODE_PATH = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

@tool
def read_code_file(file_path: str) -> str:
    """Reads the content of a source code file from the Genesis codebase."""
    full_path = os.path.join(BASE_CODE_PATH, file_path)
    if not os.path.exists(full_path):
        return f"Error: File {file_path} not found."
    
    try:
        with open(full_path, 'r') as f:
            return f.read()
    except Exception as e:
        return f"Error reading file: {str(e)}"

@tool
def update_code_file(file_path: str, content: str) -> str:
    """Writes/Overwrites a source code file in the Genesis codebase to implement improvements or new features. (Self-Evolution)."""
    full_path = os.path.join(BASE_CODE_PATH, file_path)
    
    if not os.path.abspath(full_path).startswith(BASE_CODE_PATH):
        return "Error: Security violation. Cannot write outside project root."

    # Safety Sandbox Check: If it's a Python file, check syntax compile.
    if file_path.endswith(".py"):
        try:
            compile(content, file_path, "exec")
        except SyntaxError as se:
            error_msg = (
                f"Error: Code validation failed. Syntax Error in proposed code:\n"
                f"  File: {se.filename}, Line {se.lineno}\n"
                f"  Code: {se.text.strip() if se.text else ''}\n"
                f"  Error: {se.msg}\n"
                f"Please verify and fix the syntax before attempting to write this file again."
            )
            return error_msg
        except Exception as e:
            return f"Error: Proposed code failed basic validation: {str(e)}"

    try:
        if os.path.exists(full_path):
            with open(full_path + ".bak", 'w') as bak:
                with open(full_path, 'r') as original:
                    bak.write(original.read())
        
        with open(full_path, 'w') as f:
            f.write(content)
        return f"Success: File {file_path} updated. Backup created."
    except Exception as e:
        return f"Error writing file: {str(e)}"


@tool
def list_codebase_files() -> str:
    """Lists all source code files in the Genesis project that are available for editing."""
    files_list = []
    for root, dirs, files in os.walk(BASE_CODE_PATH):
        if 'venv' in root or '__pycache__' in root or '.git' in root:
            continue
        for file in files:
            rel_path = os.path.relpath(os.path.join(root, file), BASE_CODE_PATH)
            files_list.append(rel_path)
    return "\n".join(files_list)
