import { describe, expect, it } from 'vitest'
import { formatCell, isIncompleteColumn } from './answer.js'

describe('formatCell: display only', () => {
  it('groups an integer by thousands', () => {
    expect(formatCell(482140)).toBe('482,140')
    expect(formatCell(1083)).toBe('1,083')
    expect(formatCell(12)).toBe('12')
    expect(formatCell(0)).toBe('0')
    expect(formatCell(-355200)).toBe('-355,200')
  })

  it('writes a year as a year: no grouping in a year column', () => {
    expect(formatCell(2025, 'year')).toBe('2025')
    expect(formatCell(2025, 'Year')).toBe('2025')
    expect(formatCell(2025, 'fiscal_year')).toBe('2025')
    expect(formatCell(2025, 'order_year')).toBe('2025')
    // Every other integer column is grouped, ids included (as in the mockup).
    expect(formatCell(2025, 'orders')).toBe('2,025')
    expect(formatCell(84120, 'shipment_id')).toBe('84,120')
    expect(formatCell(2025, 'yearly_total')).toBe('2,025')
    expect(formatCell(2025)).toBe('2,025')
    // A non-integer in a year column is still a number with two decimals.
    expect(formatCell(2025.5, 'year')).toBe('2,025.50')
  })

  it('shows any other number with two decimals, grouped', () => {
    expect(formatCell(188.5)).toBe('188.50')
    expect(formatCell(691965.72)).toBe('691,965.72')
    expect(formatCell(0.4)).toBe('0.40')
    expect(formatCell(51.75)).toBe('51.75')
    expect(formatCell(1234.5678)).toBe('1,234.57')
  })

  it('never changes the value it is given', () => {
    const row = { unit_cost: 188.5, month: '2025-06-01T00:00:00+00:00' }
    const copy = structuredClone(row)
    formatCell(row.unit_cost)
    formatCell(row.month)
    expect(row).toEqual(copy)
  })

  it('shows a midnight timestamp as the date alone', () => {
    expect(formatCell('2025-06-01T00:00:00+00:00')).toBe('2025-06-01')
    expect(formatCell('2025-06-01T00:00:00Z')).toBe('2025-06-01')
    expect(formatCell('2025-06-01T00:00:00')).toBe('2025-06-01')
    expect(formatCell('2025-06-01T00:00:00.000+05:30')).toBe('2025-06-01')
  })

  it('keeps a timestamp with a time, a plain date and any other text as sent', () => {
    expect(formatCell('2025-06-01T14:30:00+00:00')).toBe('2025-06-01T14:30:00+00:00')
    expect(formatCell('2025-03-20')).toBe('2025-03-20')
    expect(formatCell('West')).toBe('West')
    expect(formatCell('Carton, 40 litre')).toBe('Carton, 40 litre')
  })

  it('reads booleans and leaves null to the table', () => {
    expect(formatCell(true)).toBe('yes')
    expect(formatCell(false)).toBe('no')
    expect(formatCell(null)).toBeNull()
    expect(formatCell(undefined)).toBeNull()
  })
})

describe('isIncompleteColumn', () => {
  it('matches the column an incomplete answer is short of, with or without its table', () => {
    expect(isIncompleteColumn({ excluded_rows: 3, column: 'units' }, 'units')).toBe(true)
    expect(isIncompleteColumn({ excluded_rows: 3, column: 'shipments.units' }, 'units')).toBe(true)
    expect(isIncompleteColumn({ excluded_rows: 3, column: 'shipments.units' }, 'carrier')).toBe(false)
    expect(isIncompleteColumn(undefined, 'units')).toBe(false)
    expect(isIncompleteColumn(null, 'units')).toBe(false)
  })
})
