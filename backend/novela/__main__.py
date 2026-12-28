import uvicorn
from .app import make_app
if __name__ == "__main__":
    uvicorn.run(make_app(),host="127.0.0.1",port=8765)
