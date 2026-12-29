"""Portable, provider-independent creative direction supplied by the AI director."""
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator
from .direction import CinematicDirection

class Strict(BaseModel):
    model_config=ConfigDict(extra="forbid")

class Bible(Strict):
    trigger:str=Field(min_length=1,max_length=3000)
    consequence:str=Field(min_length=1,max_length=3000)
    exception:str=Field(min_length=1,max_length=3000)
    stake:str=Field(min_length=1,max_length=3000)
    attempts:str=Field(min_length=1,max_length=3000)
    clue:str=Field(min_length=1,max_length=3000)
    resolution:str=Field(min_length=1,max_length=3000)

class EditorialChecks(Strict):
    rule:bool
    pov:bool
    examples:bool
    stakes:bool
    attempts:bool
    twist:bool
    ending:bool
    originality:bool

class CharacterDirection(Strict):
    body:Literal["child","adult"]
    skin:str=Field(pattern=r"^#[0-9A-Fa-f]{6}$")
    hair:str=Field(pattern=r"^#[0-9A-Fa-f]{6}$")
    shirt:str=Field(pattern=r"^#[0-9A-Fa-f]{6}$")
    pants:str=Field(pattern=r"^#[0-9A-Fa-f]{6}$")
    hairstyle:Literal["short","long","curly","bald","bun","spiky"]="short"
    style:Literal["blocky","stylized","fruit"]="blocky"
    fruit:Literal["apple","strawberry","banana","orange","pear"]="apple"
    clothing:Literal["sweater","tshirt","hoodie","dress","jacket","uniform"]="sweater"
    accessory:Literal["none","glasses","hat","bow","backpack","necklace"]="none"
    voice_gender:Literal["female","male","any"]="any"
    voice_age:Literal["child","young","adult","senior","any"]="any"
    voice_speed:float=Field(default=1,ge=.75,le=1.25)
    voice_pitch:float=Field(default=0,ge=-4,le=4)
    voice_expressiveness:float=Field(default=.85,ge=0,le=1)

class SceneDirection(Strict):
    location:Literal["street","park","school","hospital","home","mansion","room","bedroom","kitchen","shop","playground","beach","forest","plaza","bus_stop"]
    action:Literal["idle","talk","wave","walk","sad","celebrate","hug","run","cry","play","give","pick_up","react"]
    camera:Literal["auto","wide","medium","close","detail"]="auto"
    mood:Literal["day","cool","warm","dramatic"]="day"
    expression:Literal["auto","neutral","happy","sad","worried","surprised","determined","angry","tender"]="auto"
    motion:Literal["auto","static","push","pull","track","orbit"]="auto"
    shot_seconds:float=Field(default=4.5,ge=1.5,le=10)
    focus:str|None=Field(default=None,max_length=64)
    lip_sync:bool=True
    end_face_light:bool=True
    rule_effect:Literal["auto","none","coins","clock","glow","barrier"]="auto"
    cast:list[str]=Field(min_length=1,max_length=4)
    props:list[Literal["coin","gift","teddy","lemonade","dog","books","phone","backpack","umbrella","ball","flower","clock","key","heart"]]=Field(default_factory=list,max_length=4)
    cinematic:CinematicDirection|None=None
    @model_validator(mode="after")
    def validate_shots(self):
        if self.cinematic:self.cinematic.validate_cast(self.cast)
        return self
    music:Literal["curiosity","comedy","sadness","hope","tension","triumph","happy","neutral","none"]="neutral"
    ambience:Literal["street","park","school","hospital","home","room","rain","neutral","none"]="none"
    effect:Literal["hook","failure","suspense","reveal","victory","steps","door","rain","neutral","none"]="none"
    music_gain:float=Field(default=.12,ge=0,le=1)
    ambience_gain:float=Field(default=.08,ge=0,le=1)
    effect_gain:float=Field(default=.35,ge=0,le=1)

class CreativePlan(Strict):
    mode:Literal["auto","review"]="auto"
    bible:Bible
    checks:EditorialChecks
    notes:str=Field(default="",max_length=5000)
    characters:dict[str,CharacterDirection]=Field(max_length=80)
    scenes:dict[str,SceneDirection]=Field(max_length=200)

    def complete(self):
        return all(v.strip() for v in self.bible.model_dump().values()) and all(self.checks.model_dump().values())
