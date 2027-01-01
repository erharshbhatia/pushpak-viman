"""Exit non-zero with a clear message when GOOGLE_API_KEY is missing (used by `make test-model`)."""

import sys

from engine.settings import Settings

if __name__ == "__main__":
    if Settings().models.google_api_key is None:
        print(
            "test-model: GOOGLE_API_KEY is not set. Model tests use the real Gemini API "
            ". Add GOOGLE_API_KEY=<your key> to .env at the repository root "
            "(see .env.example), then rerun `make test-model`.",
            file=sys.stderr,
        )
        raise SystemExit(1)
    print("test-model: GOOGLE_API_KEY found.")
