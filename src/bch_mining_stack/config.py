import ipaddress
import re
from typing import Annotated, Literal

from bch_stratum_core.config import MiningConfig
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class Fault(Exception):
    def __init__(self, code, status=422):
        super().__init__(code)
        self.code, self.status = code, status


class Model(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True, allow_inf_nan=False, hide_input_in_errors=True
    )


Port = Annotated[int, Field(ge=1, le=65535)]
Diff = Annotated[float, Field(gt=0, le=1e18)]
Id = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,80}$")]


def hostname(v):
    if not 1 <= len(v) <= 253:
        raise ValueError()
    if re.fullmatch("[0-9.]+", v):
        return str(ipaddress.IPv4Address(v))
    if any(
        not re.fullmatch("[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", s)
        for s in v.split(".")
    ):
        raise ValueError()
    return v


class RPC(Model):
    host: str = "127.0.0.1"
    port: Port
    username: str = Field(min_length=1, max_length=256, pattern="^[^:]+$")
    password: str = Field(min_length=1, max_length=1024, repr=False)
    timeout_s: int = Field(3, ge=1, le=30)
    _host = field_validator("host")(hostname)


class Stratum(Model):
    host: str = "0.0.0.0"
    port: Port
    max_miners: int = Field(20, ge=1, le=1024)
    initial_difficulty: Diff = 4096
    min_difficulty: Diff = 1024

    @field_validator("host")
    @classmethod
    def ip(cls, v):
        return str(ipaddress.IPv4Address(v))


class Jobs(Model):
    tip_poll_s: float = Field(1, ge=0.25, le=5)
    template_refresh_s: float = Field(20, ge=1, le=120)
    keepalive_s: float = Field(30, ge=1, le=120)
    tip_stale_s: float = Field(10, le=60)
    template_stale_s: float = Field(120, le=600)
    max_jobs_per_connection: int = Field(8, ge=2, le=64)


class Config(Model):
    network: Literal["mainnet", "testnet4", "scalenet", "chipnet", "regtest"]
    rpc: RPC
    stratum: Stratum
    jobs: Jobs = Jobs()

    @model_validator(mode="after")
    def ranges(self):
        j = self.jobs
        if (
            self.stratum.initial_difficulty < self.stratum.min_difficulty
            or j.tip_stale_s <= j.tip_poll_s
            or j.template_stale_s <= j.template_refresh_s
        ):
            raise ValueError()
        return self

    def mining(self):
        r = self.rpc
        return MiningConfig(
            r.username,
            r.password,
            self.network,
            r.host,
            r.port,
            r.timeout_s,
            **self.stratum.model_dump(),
            **self.jobs.model_dump(),
        )

    def safe(self):
        out = self.model_dump()
        del out["rpc"]["password"]
        out["rpc"]["password_set"] = True
        return out


class TestConfig(Model):
    candidate_config: dict


class Command(Model):
    request_id: Id
    expected_revision: int = Field(ge=0)


class Apply(Command, TestConfig):
    pass
