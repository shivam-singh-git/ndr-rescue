"""Build the real app from environment variables. Run it with `gunicorn app.main:app`."""

import functools
import logging
import os

from app.agent import Agent
from app.db import SQLITE_PREFIX, Database
from app.llm import DEFAULT_MODEL, make_classifier
from app.tms_client import DEFAULT_BASE_URL, TmsClient
from app.web import create_app

DEFAULT_DATABASE_URL = "sqlite:///data/ndr.db"


def _required(environment, name):
    """Return a variable that must be set, or stop with a message that names it."""
    value = environment.get(name)
    if not value:
        raise RuntimeError("the environment variable %s is required" % name)
    return value


def _number(environment, name, default):
    """Return a whole number from the environment, or the default when it is not set."""
    text = environment.get(name)
    if not text:
        return default
    if not text.isdecimal():
        raise RuntimeError("the environment variable %s must be a whole number" % name)
    return int(text)


def _database(url):
    """Open the database. SQLite cannot create a missing folder, so we do."""
    if url.startswith(SQLITE_PREFIX):
        folder = os.path.dirname(url[len(SQLITE_PREFIX):])
        if folder:
            os.makedirs(folder, exist_ok=True)
    return Database(url)


def _agent_settings(environment):
    """Collect the agent settings that are set. The agent has a default for each of the others."""
    settings = {}
    for name in ("REMINDER_AFTER_SECONDS", "HANDOFF_AFTER_SECONDS"):
        value = _number(environment, name, None)
        if value is not None:
            settings[name.lower()] = value
    if environment.get("OPS_CONTACT"):
        settings["ops_contact"] = environment["OPS_CONTACT"]
    settings["usd_inr"] = _decimal(environment, "USD_INR", 90.0)
    return settings


def _decimal(environment, name, default):
    """Return a number that may have decimals, or the default when it is not set."""
    try:
        return float(environment.get(name) or default)
    except ValueError:
        raise RuntimeError("the environment variable %s must be a number" % name)


def _classifier(environment):
    """Return the LLM helper when there is a key, else None so the agent runs on rules alone."""
    api_key = environment.get("ANTHROPIC_API_KEY")
    if not api_key:
        return None
    return make_classifier(api_key, model=environment.get("LLM_MODEL") or DEFAULT_MODEL)


def _names(environment, name):
    """Return the names of a list that is separated by commas, without the spaces around them."""
    return tuple(part.strip() for part in environment.get(name, "").split(",") if part.strip())


def _clock_seconds(environment):
    """Return the pause of the internal clock. Without any pause it would call the TMS without end."""
    seconds = _number(environment, "CLOCK_SECONDS", 60)
    if seconds < 1:
        raise RuntimeError("the environment variable CLOCK_SECONDS must be at least 1")
    return seconds


def _web_settings(environment):
    """Collect the settings of the web layer."""
    return {
        "eval_hooks": environment.get("EVAL_HOOKS") == "1",
        "console_password": _required(environment, "CONSOLE_PASSWORD"),
        "secret_key": _required(environment, "SECRET_KEY"),
        "internal_token": _required(environment, "INTERNAL_TOKEN"),
        "demo_tms_api_key": environment.get("DEMO_TMS_API_KEY") or None,
        "poll_max_new": _number(environment, "POLL_MAX_NEW", 20),
        "poll_max_pages": _number(environment, "POLL_MAX_PAGES", 3),
        "pilot_brands": _names(environment, "PILOT_BRANDS"),
        "cookie_secure": environment.get("COOKIE_SECURE") == "1",
        "message_fee_inr": _decimal(environment, "MESSAGE_FEE_INR", 0.0),
        "internal_clock": environment.get("INTERNAL_CLOCK") == "1",
        "clock_seconds": _clock_seconds(environment),
    }


def build_app(environment):
    """Put the database, the TMS client, the agent and the web app together."""
    logging.basicConfig(level=logging.INFO)
    # A secret store often adds a line break to a value.
    environment = {name: value.strip() for name, value in environment.items()}
    settings = _web_settings(environment)
    # Short limits, so that one chat message cannot hang for a minute.
    tms_for_key = functools.partial(
        TmsClient, base_url=environment.get("TMS_BASE_URL") or DEFAULT_BASE_URL,
        timeout_seconds=5.0, max_attempts=4)
    database = _database(environment.get("DATABASE_URL") or DEFAULT_DATABASE_URL)
    agent = Agent(database, tms_for_key, classify=_classifier(environment), settings=_agent_settings(environment))
    return create_app(agent, settings)


app = build_app(os.environ)
