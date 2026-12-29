"""Portable shot-by-shot direction shared by creative import and local storyboard."""
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator

class Strict(BaseModel):
    model_config=ConfigDict(extra="forbid")

class ActorBeat(Strict):
    character_id:str=Field(min_length=1,max_length=64)
    action:Literal["idle","talk","wave","walk","run","sad","cry","celebrate","hug","play","give","pick_up","react","kneel"]="idle"
    emotion:Literal["neutral","happy","sad","worried","surprised","determined","angry","tender"]="neutral"
    x:float=Field(default=0,ge=-4,le=4)
    y:float=Field(default=0,ge=-3,le=3)
    end_x:float|None=Field(default=None,ge=-4,le=4)
    end_y:float|None=Field(default=None,ge=-3,le=3)
    look_at:str|None=Field(default=None,max_length=64)
    energy:float=Field(default=1,ge=.2,le=1.5)

class DirectedShot(Strict):
    # Relative weights allow voice timing to stretch a scene without losing cuts.
    weight:float=Field(default=1,gt=0,le=20)
    camera:Literal["wide","medium","close","detail","over_shoulder","two_shot"]="medium"
    focus:str|None=Field(default=None,max_length=64)
    motion:Literal["static","push","pull","track","orbit"]="static"
    angle:float=Field(default=25,ge=-65,le=65)
    actors:list[ActorBeat]=Field(default_factory=list,max_length=4)
    ai_prompt:str=Field(default="",max_length=1800,description="Optional AI image-to-video motion prompt. Nonempty marks a shot for hybrid generation; use only for short non-dialogue shots (<=5 seconds after timing).")
    note:str=Field(default="",max_length=1000)

class CinematicDirection(Strict):
    shots:list[DirectedShot]=Field(default_factory=list,max_length=20)
    setting_detail:str=Field(default="",max_length=1200)
    emotional_intent:str=Field(default="",max_length=500)
    @model_validator(mode="after")
    def unique(self):
        for shot in self.shots:
            ids=[a.character_id for a in shot.actors]
            if len(set(ids))!=len(ids):raise ValueError("Duplicate actor in shot")
        return self
    def validate_cast(self,cast):
        ids=set(cast)
        for shot in self.shots:
            if shot.focus and shot.focus not in ids:raise ValueError("Shot focus outside scene cast")
            for a in shot.actors:
                if a.character_id not in ids or (a.look_at and (a.look_at not in ids or a.look_at==a.character_id)):
                    raise ValueError("Actor or gaze outside scene cast")
        return self
