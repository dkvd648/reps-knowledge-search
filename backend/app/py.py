"""Start the API with `python -m app.py` from the backend directory.

Python treats `app.py` as the `py` module inside the `app` package.
"""

from app.main import serve

if __name__ == "__main__":
    serve()
