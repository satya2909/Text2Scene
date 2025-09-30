import os
import datetime

def log_event(message: str):
    log_dir = "logs"
    os.makedirs(log_dir, exist_ok=True)  # ✅ Create logs/ if it doesn't exist

    time = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with open(os.path.join(log_dir, "project_log.txt"), "a") as f:
        f.write(f"[{time}] {message}\n")
