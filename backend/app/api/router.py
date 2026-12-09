from fastapi import APIRouter

from app.api.routes import (
    accountability,
    collections,
    admin,
    api_tokens,
    auth,
    invites,
    members,
    nodes,
    organization,
    register_node,
    registration_tokens,
    teams,
)

api_router = APIRouter(prefix="/api")
api_router.include_router(auth.router)
api_router.include_router(api_tokens.router)
api_router.include_router(teams.router)
api_router.include_router(nodes.router)
api_router.include_router(collections.router)
api_router.include_router(organization.router)
api_router.include_router(members.router)
api_router.include_router(invites.router)
api_router.include_router(registration_tokens.router)
api_router.include_router(register_node.router)
api_router.include_router(admin.router)
api_router.include_router(accountability.machine_router)
api_router.include_router(accountability.team_router)
