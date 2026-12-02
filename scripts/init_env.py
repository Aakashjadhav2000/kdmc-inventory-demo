from pathlib import Path
import secrets
import os
path = Path(__file__).resolve().parents[1] / '.env'
try:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
except FileExistsError:
    print('Existing .env retained.')
else:
    with os.fdopen(fd, 'w') as f:
        f.write('DJANGO_SECRET_KEY=' + secrets.token_hex(48) + '\nPOSTGRES_PASSWORD=' + secrets.token_hex(32) + '\nPOSTGRES_USER=kdmc\nPOSTGRES_DB=kdmc\n')
    print('Local environment generated. Do not share .env.')
