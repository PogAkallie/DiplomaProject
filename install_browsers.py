import subprocess
import sys

# Извикваме Playwright CLI през Python
subprocess.run([sys.executable, "-m", "playwright", "install"], check=True)
