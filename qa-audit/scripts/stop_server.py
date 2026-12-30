import os, signal
try:
    os.kill(31572, signal.SIGTERM)
    print('Process terminated')
except Exception as e:
    print(f'Could not terminate: {e}')
