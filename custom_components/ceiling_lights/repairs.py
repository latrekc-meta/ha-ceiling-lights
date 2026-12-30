"""Delegate the user-confirmed restart Repairs flow to ha-deploy-kit."""

from ha_deploy_kit.ha import async_create_fix_flow

__all__ = ["async_create_fix_flow"]
