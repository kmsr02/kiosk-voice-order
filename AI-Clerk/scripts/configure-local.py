"""Read a key without terminal echo and write only the ignored server .env file."""
import argparse
import getpass
import os
from pathlib import Path
import re
import secrets
import sys
import tempfile
import warnings


def configure(root, read_secret):
    """Replace credentials atomically; tests supply a temporary root and fake input."""
    target = root / '.env'
    if target.is_symlink():
        raise RuntimeError('Refusing a symbolic-link settings file')
    source = target if target.exists() else root / '.env.example'
    content = source.read_text(encoding='utf-8-sig')
    key = read_secret('Claude API key (hidden input): ').strip()
    if not re.fullmatch(r'sk-ant-[A-Za-z0-9_-]{20,}', key):
        raise RuntimeError('Invalid API key format; no file changed')
    lines = [line for line in content.splitlines()
             if not re.match(r'^\s*(?:export\s+)?(?:OPENAI_API_KEY|ANTHROPIC_API_KEY|AI_PROVIDER)\s*=', line)]
    lines.extend(['AI_PROVIDER=anthropic', 'ANTHROPIC_API_KEY=' + key])
    content = '\n'.join(lines) + '\n'
    content = content.replace('replace-with-your-kiosk-token', secrets.token_urlsafe(32))
    fd, temporary = tempfile.mkstemp(prefix='.env.', suffix='.tmp', dir=root)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as output:
            output.write(content)
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def main():
    parser = argparse.ArgumentParser(description='Store a Claude API key in the server-only .env file.')
    parser.add_argument('--provider', choices=['anthropic', 'claude'], default='anthropic')
    parser.parse_args()
    # Refuse getpass's plaintext fallback if this terminal cannot hide input.
    with warnings.catch_warnings():
        warnings.simplefilter('error', getpass.GetPassWarning)
        configure(Path(__file__).resolve().parent.parent, getpass.getpass)
    print('Server-only Claude key saved. OpenAI key removed. Credential values were not printed.')


if __name__ == '__main__':
    try:
        main()
    except (Exception, KeyboardInterrupt):
        print('Local configuration was not completed. No credential values are logged.', file=sys.stderr)
        sys.exit(1)
