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
            CREATE TABLE IF NOT EXISTS remote_revisions(job_id TEXT PRIMARY KEY, project_id TEXT NOT NULL, revision INTEGER NOT NULL);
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
            db.execute("BEGIN IMMEDIATE")
            old=db.execute("SELECT story FROM projects WHERE id=? AND revision=?",(id,revision)).fetchone()
            if old is None:return None
            prior=Story.model_validate_json(old["story"])
            # An ordinary editor save must not silently approve changed narrative with the old AI review.
            if story.creative and story.creative==prior.creative and story!=prior:
                story=story.model_copy(update={"creative":story.creative.model_copy(update={"mode":"review"})})
            result=db.execute("UPDATE projects SET story=?,updated_at=?,revision=revision+1 WHERE id=? AND revision=?",(story.model_dump_json(),utc(),id,revision))
            if result.rowcount==0: return None
            db.execute("INSERT INTO events(project_id,message,created_at) VALUES(?,?,?)",(id,"Roteiro atualizado",utc()))
        return self.get(id)
    def events(self,id):
        with self.connect() as db: return [dict(r) for r in db.execute("SELECT * FROM events WHERE project_id=? ORDER BY id DESC",(id,))]


    def apply_remote_revision(self,job_id,id,revision,story):
        """Apply once, only to the revision requested by the owner."""
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            receipt=db.execute("SELECT project_id FROM remote_revisions WHERE job_id=?",(job_id,)).fetchone()
            if receipt:return receipt["project_id"]
            if not story.creative or story.readiness():return None
            result=db.execute("UPDATE projects SET story=?,updated_at=?,revision=revision+1 WHERE id=? AND revision=?",(story.model_dump_json(),utc(),id,revision))
            if result.rowcount!=1:return None
            db.execute("INSERT INTO remote_revisions VALUES(?,?,?)",(job_id,id,revision+1))
            # A new creative revision overrides stale manual visual decisions, not media or voice assets.
            for table in ("visual_settings","timeline_settings"):
                if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone():
                    db.execute("DELETE FROM "+table+" WHERE project_id=?",(id,))
            db.execute("INSERT INTO events(project_id,message,created_at) VALUES(?,?,?)",(id,"Revisão criativa recebida via MCP",utc()))
        return id
