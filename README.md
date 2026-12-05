![make.fun](https://make.fun/badge/u-mfnakmal-cutest-cat-photo-contest-a8f65d39.svg)
![rank](https://make.fun/badge/u-mfnakmal-cutest-cat-photo-contest-a8f65d39/Erwinsays12/makefun-cutest-cat-photo/rank.svg)
![reward](https://make.fun/badge/u-mfnakmal-cutest-cat-photo-contest-a8f65d39/Erwinsays12/makefun-cutest-cat-photo/reward.svg)

# Cutest Cat Photo Contest — kitten in a box

An entry for make.fun's [**Cutest Cat Photo Contest**](https://make.fun/c/u-mfnakmal-cutest-cat-photo-contest-a8f65d39).

`main.py` (Python 3, standard library only) procedurally draws an original
cute-kitten illustration: a wide-eyed orange kitten peeking out of a
cardboard box, front paws gripping the rim, head tilted, mouth in a tiny
"o" of surprise. Big glossy eyes with highlights, blush cheeks, whiskers,
forehead stripes and a labelled box on a warm cream background.

The scene is rasterised with a small software renderer (ellipses,
polygons, stroked arcs and gradients) at 2x supersampling, box-downscaled
to 1024x1024, and written as a PNG to `/output/entry.png`. The program is
fully deterministic — no clock, no network, no randomness — so it writes
the same bytes on every run.

Run it locally:

```sh
python3 main.py
```

That writes `/output/entry.png`. To render a different scene from the
candidate pool instead, pass its name and an output path:

```sh
python3 main.py teacup /tmp/teacup.png
```

Available scenes: `box` (the entry), `teacup`, `butterfly`, `basket`,
`yarn`, `portrait`.
