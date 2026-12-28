import json, sqlite3, uuid
from pathlib import Path
from datetime import datetime, timezone
from contextlib import contextmanager
from .models import Story

def utc(): return datetime.now(timezone.utc).isoformat()

class Store:
    def __init__(self,path):
        self.path=Path(path)
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.connect() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY, story TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 1, remote_id TEXT UNIQUE);
            CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, project_id TEXT, message TEXT NOT NULL, created_at TEXT NOT NULL);
            """)
    @contextmanager
    def connect(self):
        db=sqlite3.connect(self.path,timeout=10)
        db.row_factory=sqlite3.Row
        try:
            db.execute("PRAGMA journal_mode=WAL")
            with db: yield db
        finally: db.close()
    def row(self,row):
        if row is None: return None
        result=dict(row); result["story"]=json.loads(result["story"])
        result["issues"]=Story.model_validate(result["story"]).readiness()
        result["status"]="draft" if result["issues"] else "script_ready"
        return result
    def list(self):
        with self.connect() as db: return [self.row(r) for r in db.execute("SELECT * FROM projects ORDER BY updated_at DESC")]
    def get(self,id):
        with self.connect() as db: return self.row(db.execute("SELECT * FROM projects WHERE id=?",(id,)).fetchone())
    def create(self,story,remote_id=None):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if remote_id:
                found=db.execute("SELECT * FROM projects WHERE remote_id=?",(remote_id,)).fetchone()
                if found: return self.row(found)
            id=str(uuid.uuid4()); now=utc()
            db.execute("INSERT INTO projects VALUES (?,?,?,?,?,?)",(id,story.model_dump_json(),now,now,1,remote_id))
            db.execute("INSERT INTO events(project_id,message,created_at) VALUES(?,?,?)",(id,"Importado via MCP" if remote_id else "Projeto criado",now))
        return self.get(id)
    def update(self,id,story,revision):
        with self.connect() as db:
            result=db.execute("UPDATE projects SET story=?,updated_at=?,revision=revision+1 WHERE id=? AND revision=?",(story.model_dump_json(),utc(),id,revision))
            if result.rowcount==0: return None
            db.execute("INSERT INTO events(project_id,message,created_at) VALUES(?,?,?)",(id,"Roteiro atualizado",utc()))
        return self.get(id)
    def events(self,id):
        with self.connect() as db: return [dict(r) for r in db.execute("SELECT * FROM events WHERE project_id=? ORDER BY id DESC",(id,))]
