import os


class Settings:
    @staticmethod
    def normalize_key(key: str) -> str:
        return key.strip().upper()

    async def getvar(self, key: str, default: object = None) -> object:
        norm = self.normalize_key(key)
        row = await self.client.db.settings_vars.find_one({"key": norm})
        if row and row.get("value") not in (None, ""):
            return row["value"]

        value = self.client.config.get(norm)
        if value not in (None, ""):
            return value

        env_value = os.environ.get(norm)
        if env_value:
            return env_value

        return default
