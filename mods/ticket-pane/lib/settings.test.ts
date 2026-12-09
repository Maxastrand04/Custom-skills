import { expect, test } from 'claude-code/testing'

import { SETTINGS } from './settings'

test('every colour in the settings is six-digit hex', () => {
  expect(Object.values(SETTINGS.colours).filter(c => !/^#[0-9a-fA-F]{6}$/.test(c))).toEqual([])
})

test('every symbol in the settings is one character', () => {
  const { done, halted, idle, spinner, bar } = SETTINGS.symbols
  expect([done, halted, idle, ...spinner, ...Object.values(bar).map(c => c.glyph)].filter(s => [...s].length !== 1)).toEqual([])
})
