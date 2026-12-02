"""Entry point for the isolated E2E worker."""

import asyncio

from app.workers import account_email, outbox
from tests.microsoft_e2e_fixture import install_mail_fixture

if __name__ == "__main__":
    install_mail_fixture(account_email)
    asyncio.run(outbox.main())
