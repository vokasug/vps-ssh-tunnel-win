from __future__ import annotations


class MonitorPolicy:
    def __init__(self) -> None:
        self.consecutive_failures = 0

    def restart_needed(self, check_passed: bool, process_running: bool) -> bool:
        if check_passed:
            self.consecutive_failures = 0
            return False
        if not process_running:
            self.consecutive_failures = 0
            return True
        self.consecutive_failures += 1
        if self.consecutive_failures < 3:
            return False
        self.consecutive_failures = 0
        return True

    def reset(self) -> None:
        self.consecutive_failures = 0

