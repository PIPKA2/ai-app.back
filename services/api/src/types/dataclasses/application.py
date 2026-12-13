from dataclasses import dataclass

from fastapi import APIRouter


@dataclass(frozen=True, slots=True, kw_only=True)
class ApplicationConfig:
    title: str

    routers: tuple[APIRouter, ...]

    version: str = "0.1.0"
