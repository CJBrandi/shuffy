from shuffy import App

app = App()
count = app.data.load("count", 0)


@app.on_move
def move(steps):
    global count
    count += steps


@app.on_select
def select():
    global count
    count = 0


@app.on_draw
def draw(screen):
    screen.text(0, 0, "Turn to count")
    screen.text(0, 20, count, size=3)
    screen.text(0, 53, "Click for zero")


@app.on_close
def close():
    app.data.save("count", count)


app.run()
