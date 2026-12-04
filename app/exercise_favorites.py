"""Persist the owner's favorite exercises independently of routines and logged sets."""

from contextlib import closing

from shared_server import EXERCISE_PATTERN


class ExerciseFavoritesStore:
    def __init__(self, connect, *, read_plan, catalog, redirects):
        self.connect = connect
        self.read_plan = read_plan
        self.catalog_ids = frozenset(catalog)
        self.redirects = dict(redirects)
        with closing(self.connect()) as connection, connection:
            connection.execute("""
                CREATE TABLE IF NOT EXISTS owner_exercise_favorites (
                    exercise_id TEXT PRIMARY KEY NOT NULL
                )
            """)

    @staticmethod
    def read_ids(connection):
        return [exercise_id for exercise_id, in connection.execute("""
            SELECT exercise_id FROM owner_exercise_favorites ORDER BY exercise_id
        """)]

    def read(self, require_owner):
        with closing(self.connect()) as connection, connection:
            connection.execute("BEGIN")
            require_owner(connection)
            return {"exerciseIds": self.read_ids(connection)}

    def write(self, payload, require_owner):
        if not isinstance(payload, dict) or payload.keys() != {"exerciseId", "saved"}:
            raise ValueError("Send an exercise ID and saved flag.")
        exercise_id, saved = payload["exerciseId"], payload["saved"]
        if not isinstance(exercise_id, str) or not EXERCISE_PATTERN.fullmatch(exercise_id) or type(saved) is not bool:
            raise ValueError("Use a valid exercise ID and a true or false saved flag.")

        with closing(self.connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            require_owner(connection)
            if saved:
                plan = self.read_plan(connection)
                if not any(item["id"] == exercise_id for item in plan["customExercises"]):
                    exercise_id = self.redirects.get(exercise_id, exercise_id)
                    if exercise_id not in self.catalog_ids:
                        return None
                connection.execute("""
                    INSERT INTO owner_exercise_favorites (exercise_id) VALUES (?)
                    ON CONFLICT(exercise_id) DO NOTHING
                """, (exercise_id,))
            else:
                # Delete the exact saved ID, including a favorite from an older catalog or a removed custom exercise.
                connection.execute("DELETE FROM owner_exercise_favorites WHERE exercise_id = ?", (exercise_id,))
            return {"exerciseIds": self.read_ids(connection)}
