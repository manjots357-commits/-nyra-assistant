import re

with open("app/core/system_status.py", "r") as f:
    content = f.read()

# Replace the socket.socket(...) logic with socket.create_connection(...)
search_block = """        try:
            # Use context manager and instance timeout to avoid global state mutation
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                sock.settimeout(timeout)
                sock.connect(("1.1.1.1", 53))
            _last_network_status = True"""

replace_block = """        try:
            # Use create_connection context manager and instance timeout to avoid global state mutation
            with socket.create_connection(("1.1.1.1", 53), timeout=timeout):
                pass
            _last_network_status = True"""

content = content.replace(search_block, replace_block)

with open("app/core/system_status.py", "w") as f:
    f.write(content)
