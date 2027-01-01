"""Offline only: no PYNQ, hardware access, bitstream download or Vivado needed."""
from pathlib import Path
import os
import subprocess
import sys

HERE = Path(__file__).resolve().parent


def main():
    for f in HERE.glob('*/*.py'):
        if f.parent.name != 'build':
            compile(f.read_bytes(), str(f), 'exec')
    env = dict(os.environ, PYTHONPATH=str(HERE))
    def run(*args):
        subprocess.check_call([sys.executable, '-B'] + list(args), cwd=str(HERE), env=env)
    run('ab30/guard.py')
    run('ab30/run_display_chain.py', '--help')
    # The four- and five-store reference drivers have the same module name.
    # Give each variant a clean module cache.
    for variant in ('display_lite', 'native5', 'buffered', 'zero_copy'):
        print(variant, flush=True)
        run('-m', 'unittest', 'discover', '-s', variant, '-v')


if __name__ == '__main__':
    main()
