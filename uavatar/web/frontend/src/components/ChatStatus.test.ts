import { stageFor } from './ChatStatus'

it('indicator follows real session events and clears on finish, interrupt and error', () => {
  expect(['transcript.partial', 'transcript.processing', 'transcript.final', 'assistant.response', 'assistant.speaking'].map(stageFor))
    .toEqual(['listening', 'processing', 'thinking', 'preparing', 'idle'])
  for (const t of ['assistant.finished', 'session.interrupted', 'session.error']) expect(stageFor(t)).toBe('idle')
  expect(stageFor('session.heartbeat')).toBeNull()
})
