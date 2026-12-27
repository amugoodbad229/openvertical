---
name: aero-ground
description: Workflows for blunt things and things near the ground. Cars, trucks, housings and drones in the wind, buildings, roofs, solar panels, natural wind and people walking in it, wings close to the ground.
---

# Cars, buildings, wind near the ground

Read aero-study first. Behind blunt things the wake makes most of the force. Where the air leaves the surface decides: at a sharp edge the methods agree, on a round one they do not. So look for that line first in every picture, and show the moving vortices behind the body (`ovair.py`) beside the forces.

## Vehicle or body

1. What moves: the road, the wheels, the air? In a tunnel often none of them. Compute what the comparison measured, then the real thing.
2. Which details matter: underside, wheels, mirrors, cooling air. Leave out one at a time to find out.
3. Known body of the same kind with the same rear end. A match on another rear end proves nothing.
4. Steady run, then look: is the wake lopsided or does the force wander? Then it changes in time, and the mean needs a run over time.
5. For design work compare changes with everything else kept the same. Repeat the first shape to learn how much a repeat differs; only larger changes count.
6. When a value itself is needed, resolve the large eddies of the wake (`ovair.py` where edges are sharp). Estimate the cost first.

Lift, mostly at the rear, is less certain than drag. Report front and rear apart.

## Wind on a building

1. The wind of the place: speed over height for sea, land or town, turbulence, and how often from which side. From the code or a weather station, with source.
2. Empty land first. The wind that enters must arrive unchanged where the building will stand. If not, ground and inlet do not fit each other: repair that before anything else.
3. Borders far enough that the building blocks only a few percent of the way. Move them once.
4. Neighbours that are as high or closer than some heights belong in the model.
5. Known case with the same shape and wind, comparing pressure on front, roof and rear one by one. The roof edge shows a poor turbulence model first.
6. All wind directions in even steps. The worst one is seldom square to a wall.
7. Mean loads from a steady run. Peaks on glass and roof edges, and swinging, need eddies in time (`ovair.py`), and for peaks also eddies in the wind that comes in. Slender ones: aero-moving.

A permit needs the building code. The computed value stands beside it, not in its place.

## People in the wind

Mean speed at head height for each direction, multiplied with how often that direction blows, against the limits for sitting, standing and walking of a named standard. Behind buildings steady methods are least certain, so mark those places.

## Close to the ground

1. Gap against chord. Where the layers of wing and ground meet, the gap itself needs cells.
2. Moving ground or not, as in the comparison.
3. Go down in small steps. Force rises, then collapses; the height of the collapse is uncertain, the trend is not.
4. Side plates and tyres change more than the model does: draw them as they are.
