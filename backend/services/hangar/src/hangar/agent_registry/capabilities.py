"""Record observed coding-tool capabilities alongside confirmed effective settings."""

from psycopg.types.json import Jsonb


async def observe(connection, node_id, provider, session, effective, *, connector_id=1):
    await connection.execute(
        "INSERT INTO hangar.connector_observation "
        "(node_id,connector_id,supported_settings,capabilities) VALUES (%s,%s,%s,%s)",
        (
            node_id,
            connector_id,
            Jsonb([{"model": effective["model"], "efforts": sorted(session.choices("effort"))}]),
            Jsonb(
                {
                    "agent": provider.info.get("agentInfo"),
                    "agent_capabilities": provider.info.get("agentCapabilities", {}),
                    "steering": ((provider.info.get("_meta") or {}).get("steering") or {}).get(
                        "supported", False
                    ),
                    "models_offered": sorted(session.choices("model")),
                }
            ),
        ),
    )
