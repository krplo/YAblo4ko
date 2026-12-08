"""Battlesnake HTTP handlers. The decision logic lives in the `snake` package."""
import typing

from snake import timing
from snake.brain import choose_move


# Appearance on play.battlesnake.com: a cute white-and-blue snake.
def info() -> typing.Dict:
    return {
        "apiversion": "1",
        "author": "krplo",
        "color": "#9ED8FF",
        "head": "beluga",
        "tail": "round-bum",
        "version": "1.0.0",
    }


def start(game_state: typing.Dict):
    print(f"GAME START {game_state['game']['id']} vs {len(game_state['board']['snakes'])} snakes", flush=True)


def end(game_state: typing.Dict):
    timing.forget(game_state)
    alive = [s["name"] for s in game_state["board"]["snakes"]]
    print(f"GAME OVER {game_state['game']['id']} turn={game_state['turn']} alive={alive}\n", flush=True)


def move(game_state: typing.Dict) -> typing.Dict:
    return choose_move(game_state)


handlers = {"info": info, "start": start, "move": move, "end": end}

if __name__ == "__main__":
    from server import run_server

    run_server(handlers)
