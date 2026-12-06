import { expect, test } from 'claude-code/testing'

import { SETTINGS } from './settings'

test('every colour in the settings is six-digit hex', () => {
  expect(Object.values(SETTINGS.colours).filter(c => !/^#[0-9a-fA-F]{6}$/.test(c))).toEqual([])
})

test('every row symbol in the settings is one character', () => {
  const { done, failed, idle, spinner } = SETTINGS.symbols
  expect([done, failed, idle, ...spinner].filter(s => [...s].length !== 1)).toEqual([])
})
