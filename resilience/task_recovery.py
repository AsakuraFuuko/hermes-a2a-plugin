#!/usr/bin/env python3
"""A2A Task Recovery — Persist and recover in-progress tasks from filesystem."""

import asyncio
import json
import logging
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger("a2a-plugin.resilience.task-recovery")


@dataclass
class TaskCheckpoint:
    """Checkpoint data for a single task."""

    task_id: str
    context_id: str
    session_id: str
    created_at: float
    updated_at: float
    status: str  # "working", "completed", "failed"
    user_message: str
    accumulated_response: str = ""
    api_calls: int = 0
    error: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict:
        """Convert to dictionary for JSON serialization."""
        return {
            "task_id": self.task_id,
            "context_id": self.context_id,
            "session_id": self.session_id,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "status": self.status,
            "user_message": self.user_message,
            "accumulated_response": self.accumulated_response,
            "api_calls": self.api_calls,
            "error": self.error,
            "metadata": self.metadata,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "TaskCheckpoint":
        """Create from dictionary."""
        return cls(
            task_id=data["task_id"],
            context_id=data["context_id"],
            session_id=data["session_id"],
            created_at=data["created_at"],
            updated_at=data["updated_at"],
            status=data["status"],
            user_message=data["user_message"],
            accumulated_response=data.get("accumulated_response", ""),
            api_calls=data.get("api_calls", 0),
            error=data.get("error"),
            metadata=data.get("metadata", {}),
        )

    @property
    def age_seconds(self) -> float:
        """Get age in seconds."""
        return time.time() - self.created_at

    def get_file_path(self, base_dir: Path) -> Path:
        """Get file path for this checkpoint."""
        return base_dir / f"{self.task_id}.json"


@dataclass
class TaskRecoveryConfig:
    """Configuration for task recovery."""

    enabled: bool = True
    recovery_dir: str = "~/.hermes/plugins/a2a/recovery"
    save_interval_seconds: float = 10.0
    max_age_hours: float = 24.0
    auto_recovery: bool = True


class TaskRecoveryManager:
    """
    Manages task checkpointing and recovery.

    - Saves in-progress tasks to filesystem at regular intervals
    - Recovers tasks on startup
    - Cleans up old checkpoints
    """

    def __init__(self, config: TaskRecoveryConfig):
        self.config = config
        self._recovery_dir = Path(config.recovery_dir).expanduser()
        self._checkpoints: Dict[str, TaskCheckpoint] = {}
        self._running = False
        self._save_task: Optional[asyncio.Task] = None

        # Ensure recovery directory exists
        self._recovery_dir.mkdir(parents=True, exist_ok=True)

        logger.info(
            "TaskRecoveryManager initialized (dir=%s, interval=%ds, max_age=%dh)",
            self._recovery_dir,
            config.save_interval_seconds,
            config.max_age_hours,
        )

    def create_checkpoint(
        self,
        task_id: str,
        context_id: str,
        session_id: str,
        user_message: str,
    ) -> TaskCheckpoint:
        """Create a new checkpoint for a task."""
        checkpoint = TaskCheckpoint(
            task_id=task_id,
            context_id=context_id,
            session_id=session_id,
            created_at=time.time(),
            updated_at=time.time(),
            status="working",
            user_message=user_message,
        )
        self._checkpoints[task_id] = checkpoint
        logger.debug("Created checkpoint for task %s", task_id)
        return checkpoint

    def update_checkpoint(
        self,
        task_id: str,
        status: Optional[str] = None,
        accumulated_response: Optional[str] = None,
        api_calls: Optional[int] = None,
        error: Optional[str] = None,
    ) -> None:
        """Update an existing checkpoint."""
        if task_id not in self._checkpoints:
            logger.warning("Checkpoint not found for task %s", task_id)
            return

        checkpoint = self._checkpoints[task_id]
        checkpoint.updated_at = time.time()

        if status:
            checkpoint.status = status
        if accumulated_response is not None:
            checkpoint.accumulated_response = accumulated_response
        if api_calls is not None:
            checkpoint.api_calls = api_calls
        if error:
            checkpoint.error = error

        logger.debug("Updated checkpoint for task %s (status=%s)", task_id, status)

    def complete_checkpoint(self, task_id: str) -> None:
        """Mark a checkpoint as completed and remove it."""
        if task_id in self._checkpoints:
            checkpoint = self._checkpoints[task_id]
            checkpoint.status = "completed"
            self._save_checkpoint(checkpoint)
            del self._checkpoints[task_id]
            logger.debug("Completed checkpoint for task %s", task_id)

    def fail_checkpoint(self, task_id: str, error: str) -> None:
        """Mark a checkpoint as failed and remove it."""
        if task_id in self._checkpoints:
            checkpoint = self._checkpoints[task_id]
            checkpoint.status = "failed"
            checkpoint.error = error
            self._save_checkpoint(checkpoint)
            del self._checkpoints[task_id]
            logger.debug("Failed checkpoint for task %s: %s", task_id, error)

    def _save_checkpoint(self, checkpoint: TaskCheckpoint) -> None:
        """Save a checkpoint to filesystem."""
        try:
            file_path = checkpoint.get_file_path(self._recovery_dir)
            with open(file_path, "w") as f:
                json.dump(checkpoint.to_dict(), f, indent=2)
            logger.debug("Saved checkpoint: %s", file_path)
        except Exception as e:
            logger.error("Failed to save checkpoint %s: %s", checkpoint.task_id, e)

    async def _run_save_loop(self) -> None:
        """Periodic save loop."""
        import asyncio

        logger.info(
            "Task recovery save loop started (interval=%ds)",
            self.config.save_interval_seconds,
        )

        while self._running:
            try:
                await asyncio.sleep(self.config.save_interval_seconds)

                # Save all active checkpoints
                for checkpoint in list(self._checkpoints.values()):
                    self._save_checkpoint(checkpoint)

                # Cleanup old checkpoints
                self._cleanup_old_checkpoints()

            except asyncio.CancelledError:
                logger.info("Task recovery save loop stopped")
                break

            except Exception as e:
                logger.exception("Error in save loop: %s", e)
                await asyncio.sleep(self.config.save_interval_seconds)

    def _cleanup_old_checkpoints(self) -> None:
        """Remove checkpoints older than max_age_hours."""
        max_age_seconds = self.config.max_age_hours * 3600
        now = time.time()
        removed = 0

        for file_path in self._recovery_dir.glob("*.json"):
            try:
                mtime = file_path.stat().st_mtime
                if now - mtime > max_age_seconds:
                    file_path.unlink()
                    removed += 1
                    logger.debug("Removed old checkpoint: %s", file_path)
            except Exception as e:
                logger.warning("Failed to cleanup checkpoint %s: %s", file_path, e)

        if removed > 0:
            logger.info("Cleaned up %d old checkpoint(s)", removed)

    def load_checkpoints(self) -> List[TaskCheckpoint]:
        """Load all checkpoints from filesystem."""
        checkpoints = []

        for file_path in self._recovery_dir.glob("*.json"):
            try:
                with open(file_path) as f:
                    data = json.load(f)
                    checkpoint = TaskCheckpoint.from_dict(data)
                    checkpoints.append(checkpoint)
            except Exception as e:
                logger.warning("Failed to load checkpoint %s: %s", file_path, e)

        logger.info("Loaded %d checkpoint(s) from filesystem", len(checkpoints))
        return checkpoints

    def get_incomplete_tasks(self) -> List[TaskCheckpoint]:
        """Get all incomplete (working) tasks."""
        checkpoints = self.load_checkpoints()
        return [cp for cp in checkpoints if cp.status == "working"]

    async def recover_tasks(
        self,
        recovery_callback,
    ) -> List[Dict[str, Any]]:
        """
        Recover incomplete tasks.

        Args:
            recovery_callback: Async function to call for each task.
                              Signature: async def callback(checkpoint: TaskCheckpoint) -> dict

        Returns:
            List of recovery results
        """
        incomplete = self.get_incomplete_tasks()

        if not incomplete:
            logger.info("No incomplete tasks to recover")
            return []

        logger.info("Recovering %d incomplete task(s)...", len(incomplete))
        results = []

        for checkpoint in incomplete:
            try:
                logger.info(
                    "Recovering task %s (session=%s, age=%.1fm)",
                    checkpoint.task_id,
                    checkpoint.session_id,
                    checkpoint.age_seconds / 60,
                )

                # Call recovery callback
                result = await recovery_callback(checkpoint)
                results.append(
                    {
                        "task_id": checkpoint.task_id,
                        "success": True,
                        "result": result,
                    }
                )

                # Remove recovered checkpoint
                checkpoint.get_file_path(self._recovery_dir).unlink(missing_ok=True)

            except Exception as e:
                logger.exception("Failed to recover task %s: %s", checkpoint.task_id, e)
                results.append(
                    {
                        "task_id": checkpoint.task_id,
                        "success": False,
                        "error": str(e),
                    }
                )

        logger.info(
            "Recovery complete: %d/%d tasks recovered",
            sum(1 for r in results if r["success"]),
            len(results),
        )

        return results

    def start(self) -> None:
        """Start the recovery manager."""
        import asyncio

        if self._running:
            logger.warning("Task recovery manager already running")
            return

        self._running = True
        self._save_task = asyncio.create_task(self._run_save_loop())
        logger.info("Task recovery manager started")

    def stop(self) -> None:
        """Stop the recovery manager."""
        if not self._running:
            return

        self._running = False

        # Save all checkpoints before stopping
        for checkpoint in list(self._checkpoints.values()):
            self._save_checkpoint(checkpoint)

        if self._save_task:
            self._save_task.cancel()
            logger.info("Task recovery manager stopping...")

    def get_stats(self) -> dict:
        """Get recovery manager statistics."""
        checkpoints = self.load_checkpoints()

        return {
            "enabled": self.config.enabled,
            "recovery_dir": str(self._recovery_dir),
            "active_checkpoints": len(self._checkpoints),
            "persisted_checkpoints": len(checkpoints),
            "incomplete_tasks": len(
                [cp for cp in checkpoints if cp.status == "working"]
            ),
            "save_interval_seconds": self.config.save_interval_seconds,
            "max_age_hours": self.config.max_age_hours,
        }


# -------------------------------------------------------------------------
# Factory functions
# -------------------------------------------------------------------------


def _coerce_recovery_config(config: Any) -> TaskRecoveryConfig:
    """Normalize plugin config objects into runtime TaskRecoveryConfig."""
    if isinstance(config, TaskRecoveryConfig):
        return config

    return TaskRecoveryConfig(
        enabled=bool(getattr(config, "enabled", True)),
        recovery_dir=str(getattr(config, "recovery_dir", "~/.hermes/plugins/a2a/recovery")),
        save_interval_seconds=float(getattr(config, "save_interval_seconds", 10.0)),
        max_age_hours=float(getattr(config, "max_age_hours", 24.0)),
        auto_recovery=bool(getattr(config, "auto_recovery", True)),
    )



def create_recovery_manager(config: Any = None) -> Optional[TaskRecoveryManager]:
    """Create recovery manager preferring plugin config over environment variables."""
    if config is not None:
        normalized = _coerce_recovery_config(config)
        if not normalized.enabled:
            logger.info("Task recovery disabled via plugin config")
            return None
        logger.info(
            "Task recovery enabled from plugin config (dir=%s, interval=%ss, max_age=%sh)",
            normalized.recovery_dir,
            normalized.save_interval_seconds,
            normalized.max_age_hours,
        )
        return TaskRecoveryManager(normalized)

    return create_recovery_manager_from_env()



def create_recovery_manager_from_env() -> Optional[TaskRecoveryManager]:
    """Create recovery manager from environment variables."""
    enabled = os.environ.get("A2A_TASK_RECOVERY_ENABLED", "true").lower() == "true"

    if not enabled:
        logger.info("Task recovery disabled via A2A_TASK_RECOVERY_ENABLED=false")
        return None

    recovery_dir = os.environ.get(
        "A2A_TASK_RECOVERY_DIR", "~/.hermes/plugins/a2a/recovery"
    )
    save_interval = float(os.environ.get("A2A_TASK_RECOVERY_SAVE_INTERVAL", "10"))
    max_age = float(os.environ.get("A2A_TASK_RECOVERY_MAX_AGE", "24"))
    auto_recovery = (
        os.environ.get("A2A_TASK_RECOVERY_AUTO_RECOVERY", "true").lower() == "true"
    )

    config = TaskRecoveryConfig(
        enabled=enabled,
        recovery_dir=recovery_dir,
        save_interval_seconds=save_interval,
        max_age_hours=max_age,
        auto_recovery=auto_recovery,
    )

    logger.info(
        "Task recovery enabled (dir=%s, interval=%ds, max_age=%dh)",
        recovery_dir,
        save_interval,
        max_age,
    )

    return TaskRecoveryManager(config)
