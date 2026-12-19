"""Run the CycleTwin web workspace on the existing loopback-only HTTP service."""
from agent.server import main
from . import api


if __name__ == "__main__":
    main(workbench=api)
