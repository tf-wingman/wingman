"""Record observed coding-tool capabilities alongside confirmed effective settings."""

from psycopg.types.json import Jsonb


async def observe(connection, node_id, provider, session, effective, *, connector_id=1):
    return await record(
        connection,
        node_id,
        provider,
        getattr(
            provider,
            "supported_settings",
            [{"model": effective["model"], "efforts": sorted(session.choices("effort"))}],
        ),
        connector_id=connector_id,
        models=sorted(session.choices("model")),
    )


async def record(connection, node_id, provider, supported_settings, *, connector_id, models=None):
    capabilities = {
        "agent": provider.info.get("agentInfo"),
        "agent_capabilities": provider.info.get("agentCapabilities", {}),
        "steering": ((provider.info.get("_meta") or {}).get("steering") or {}).get(
            "supported", False
        ),
        "models_offered": models
        if models is not None
        else [item["model"] for item in supported_settings],
    }
    saved = await (
        await connection.execute(
            "INSERT INTO hangar.connector_observation "
            "(node_id,connector_id,supported_settings,capabilities) VALUES (%s,%s,%s,%s) "
            "RETURNING observed_at",
            (
                node_id,
                connector_id,
                Jsonb(supported_settings),
                Jsonb(capabilities),
            ),
        )
    ).fetchone()
    return {
        "observed_at": saved["observed_at"],
        "supported_settings": supported_settings,
        "capabilities": capabilities,
    }
