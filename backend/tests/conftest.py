"""Test setup. Unit tests need nothing; integration tests need Postgres and Redis
(`docker compose up -d postgres redis`) and are skipped when those are unreachable."""

import os

os.environ.update(
    {
        "ANCORA_ENV": "test",
        "ANCORA_DATABASE_URL": os.environ.get(
            "ANCORA_TEST_DATABASE_URL", "postgresql+asyncpg://ancora:ancora@localhost:5433/ancora_test"
        ),
        "ANCORA_REDIS_URL": os.environ.get("ANCORA_TEST_REDIS_URL", "redis://localhost:6380/15"),
        "ANCORA_EMBEDDING_PROVIDER": "fake",
        "ANCORA_RERANKER_MODEL": "",
        "ANCORA_LLM_PROVIDER": "extractive",
        "ANCORA_ADMIN_API_KEY": "test-admin-key",
        "ANCORA_STORAGE_DIR": "/tmp/ancora-test-uploads",
        "ANCORA_RATE_LIMIT_PER_MINUTE": "1000",
    }
)
