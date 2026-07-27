import subprocess
import sys

subprocess.run([sys.executable, "-m", "playwright", "install"], check=True)
