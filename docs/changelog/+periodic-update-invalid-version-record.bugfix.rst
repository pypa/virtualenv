Reject cached wheel update-log entries with a missing ``found_date`` or non-string ``source`` in
``NewVersion.from_dict`` so ``UpdateLog.from_app_data`` discards malformed logs instead of crashing later during version
selection.
