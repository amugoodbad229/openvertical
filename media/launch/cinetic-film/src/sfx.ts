// Written by scripts/sfx.mjs get: the sounds in public/sfx (never committed). Credits: node scripts/sfx.mjs credits
export const sfx = {
  'mixkit-1125': { src: 'sfx/mixkit-1125.wav', leadMs: 6 }, // key: Typewriter soft click
  'kenney-interface-click_003': { src: 'sfx/kenney-interface-click_003.ogg', leadMs: 0 }, // click.soft: Interface Sounds: click 003
  'mixkit-3124': { src: 'sfx/mixkit-3124.wav', leadMs: 0 }, // click.soft: Modern technology select
  'mixkit-1133': { src: 'sfx/mixkit-1133.wav', leadMs: 41 }, // shutter: Camera shutter click
  'mixkit-1430': { src: 'sfx/mixkit-1430.wav', leadMs: 19 }, // shutter: Camera shutter hard click
  'mixkit-2070': { src: 'sfx/mixkit-2070.wav', leadMs: 1 }, // impact: Light impact on the ground
} as const;
