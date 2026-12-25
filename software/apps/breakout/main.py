from game import BALL, BRICK_H, BRICK_W, BRICKS_Y, PADDLE_W, PADDLE_Y, TOP, WIDTH, Game

from shuffy import App

app = App()
game = Game()
best = app.data.load("best", 0)


def keep_best():
    global best
    if game.score > best:
        best = game.score
        app.data.save("best", best)


@app.on_move
def move(steps):
    game.move(steps)


@app.on_select
def select():
    game.launch()


@app.on_tick(fps=30)
def tick(dt):
    lives = game.lives
    game.update(dt)
    if game.lives < lives:
        print("ball lost")
    if game.state == "over":
        keep_best()


@app.on_close
def close():
    keep_best()


@app.on_draw
def draw(screen):
    screen.text(0, -2, game.score)
    for i in range(game.lives):
        screen.rect(WIDTH - 4 - i * 6, 3, BALL, BALL, fill=True)
    screen.line(0, TOP - 1, WIDTH - 1, TOP - 1)
    for column, row in game.bricks:
        screen.rect(column * BRICK_W, BRICKS_Y + row * BRICK_H, BRICK_W - 1, BRICK_H - 1, fill=row % 2 == 0)
    screen.rect(game.paddle_x, PADDLE_Y, PADDLE_W, 3, fill=True)
    if game.state == "over":
        screen.text(37, 38, "Game over")
        screen.text(34, 48, f"Best {best}")
    else:
        screen.rect(*game.ball, BALL, BALL, fill=True)
        if game.state == "ready":
            screen.text(40, 40, f"Level {game.level}")


app.run()
