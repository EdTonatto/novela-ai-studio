from typing import Literal
from .creative import CreativePlan
from pydantic import BaseModel, ConfigDict, Field, model_validator

class Character(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    name: str = Field(min_length=1,max_length=100)
    role: str = ""
    visual: str = ""
    voice_profile: str = ""

class Line(BaseModel):
    model_config = ConfigDict(extra="forbid")
    character_id: str
    text: str = Field(min_length=1,max_length=3000)
    kind: Literal["narration","dialogue"] = "narration"
    emotion: str = "neutral"
    acting_note: str = ""
    pace: Literal["slow","normal","fast"] = "normal"

class Scene(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    stage: Literal["rule","example","problem","attempt","twist","ending"]
    duration_seconds: float = Field(gt=0,le=180)
    location: str = ""
    visual_direction: str = ""
    lines: list[Line] = Field(default_factory=list,max_length=100)

class Story(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal["1.0"] = "1.0"
    title: str = Field(min_length=1,max_length=200)
    language: str = "pt-BR"
    style: str = "blocky-original-3d"
    target_duration_seconds: int = Field(default=150,ge=120,le=180)
    aspect_ratio: Literal["9:16"] = "9:16"
    voice_mode: Literal["turbo","instant","smart"] = "smart"
    rule: str = ""
    new_rule: str = ""
    synopsis: str = ""
    characters: list[Character] = Field(default_factory=list,max_length=80)
    scenes: list[Scene] = Field(default_factory=list,max_length=200)
    creative: CreativePlan | None = None
    @model_validator(mode="after")
    def references(self):
        ids = [c.id for c in self.characters]
        if len(ids)!=len(set(ids)): raise ValueError("IDs de personagens duplicados")
        scene_ids = [s.id for s in self.scenes]
        if len(scene_ids)!=len(set(scene_ids)): raise ValueError("IDs de cenas duplicados")
        for s in self.scenes:
            for line in s.lines:
                if line.character_id not in ids: raise ValueError(f"Personagem inexistente: {line.character_id}")
        if self.creative:
            if set(self.creative.characters)!=set(ids) or set(self.creative.scenes)!=set(scene_ids):
                raise ValueError("Direção criativa deve cobrir todos os IDs de personagens e cenas.")
            for d in self.creative.scenes.values():
                if not set(d.cast)<=set(ids) or len(d.cast)!=len(set(d.cast)) or (d.focus is not None and d.focus not in d.cast):
                    raise ValueError("Elenco ou foco inválido na direção criativa.")
        return self

    def readiness(self):
        issues=[]
        stages=[s.stage for s in self.scenes]
        expected=["rule"]+["example"]*4+["problem"]+["attempt"]*3+["twist","ending"]
        # multiple adjacent scenes per story beat are not yet supported in v1
        if stages!=expected: issues.append("Estrutura esperada: regra, 4 exemplos, problema, 3 tentativas, plot twist, final.")
        if not self.rule.strip() or not self.new_rule.strip(): issues.append("Preencha a regra inicial e a nova regra.")
        if not self.characters: issues.append("Adicione o elenco.")
        if self.scenes and self.scenes[0].duration_seconds>2: issues.append("A cena da regra deve ter até 2 segundos.")
        if self.scenes and self.scenes[-1].duration_seconds<20: issues.append("Reserve pelo menos 20 segundos ao final.")
        if abs(sum(s.duration_seconds for s in self.scenes)-self.target_duration_seconds)>0.05: issues.append("A duração das cenas difere da duração alvo.")
        return issues

