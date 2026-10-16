import { describe, it, expect } from 'vitest';
import {
  daysIn, lastDay, parseCsv, perDay, periodLabel, rowsFromCsv, snapStart, startProblem, valueProblem,
} from './budgetPeriods';

describe('periods', () => {
  it('snaps a date to the start of its period', () => {
    expect(snapStart('month', '2026-10-17')).toBe('2026-10-01');
    expect(snapStart('week', '2026-10-18')).toBe('2026-10-12');   // Sunday -> Monday before
    expect(snapStart('week', '2026-10-12')).toBe('2026-10-12');   // already Monday
    expect(snapStart('week', '2027-01-01')).toBe('2026-12-28');   // across a year end
    expect(snapStart('day', '2026-10-17')).toBe('2026-10-17');
  });

  it('counts days, leap years included', () => {
    expect(daysIn('month', '2026-02-01')).toBe(28);
    expect(daysIn('month', '2028-02-01')).toBe(29);
    expect(daysIn('month', '2026-10-01')).toBe(31);
    expect(daysIn('week', '2026-10-12')).toBe(7);
    expect(lastDay('month', '2026-12-01')).toBe('2026-12-31');
    expect(lastDay('week', '2026-12-28')).toBe('2027-01-03');
  });

  it('names the right start date, as the server does', () => {
    expect(startProblem('month', '2026-10-02')).toBe('month budgets start on the 1st: did you mean 2026-10-01?');
    expect(startProblem('week', '2026-10-18')).toBe('week budgets start on a Monday: did you mean 2026-10-12?');
    expect(startProblem('day', '2026-10-18')).toBeNull();
    expect(startProblem('day', '2026-02-30')).toBe('enter a date as YYYY-MM-DD');
  });

  it('labels periods like the API', () => {
    expect(periodLabel('month', '2026-10-01')).toBe('Oct 2026');
    expect(periodLabel('week', '2026-10-12')).toBe('w/c 12 Oct 2026');
    expect(periodLabel('day', '2026-10-05')).toBe('5 Oct 2026');
  });

  it('checks values', () => {
    expect(valueProblem('2500')).toBeNull();
    expect(valueProblem('1.50000')).toBeNull();
    expect(valueProblem('1.23456')).toBe('at most 4 decimal places');
    expect(valueProblem('-1')).not.toBeNull();
    expect(valueProblem('abc')).not.toBeNull();
    expect(perDay('3100', 'month', '2026-10-01')).toBe('100');
  });
});

const HEADER = 'company_code,facility_code,warehouse_code,section_code,activity_code,period_type,period_start,budget_value,notes';

describe('CSV', () => {
  it('parses quotes, doubled quotes, CRLF and a BOM', () => {
    expect(parseCsv('\uFEFFa,"b,c","say ""hi"""\r\n1,2,3\r\n\r\n')).toEqual([
      ['a', 'b,c', 'say "hi"'], ['1', '2', '3']]);
  });

  it('turns a template file into rows', () => {
    const { rows, problems } = rowsFromCsv(
      `${HEADER}\nCLICK,1,01,,picks,month,2026-11-01,"250,000",whole warehouse\nCLICK,1,01,03,pick_capacity,Week,2026-11-02,70000,\n`);
    expect(problems).toEqual([]);
    expect(rows).toHaveLength(2);
    expect(rows[0]).toMatchObject({ section_code: '', budget_value: '250000', notes: 'whole warehouse' });
    expect(rows[1]).toMatchObject({ section_code: '03', period_type: 'week', notes: null });
  });

  it('reports a bad header without reading rows', () => {
    const { rows, problems } = rowsFromCsv('company_code,warehouse,budget_value\nCLICK,01,5\n');
    expect(rows).toEqual([]);
    expect(problems[0].message).toMatch(/missing column\(s\): facility_code, warehouse_code/);
    expect(problems[0].message).toMatch(/unknown column\(s\): warehouse/);
  });

  it('reports row problems by data row number', () => {
    const { problems } = rowsFromCsv(
      `${HEADER}\nCLICK,1,01,,picks,month,2026-11-02,5,\nCLICK,1,01,,,quarter,2026-11-01,x,\n`);
    expect(problems).toEqual([
      { row: 1, message: 'month budgets start on the 1st: did you mean 2026-11-01?' },
      { row: 2, message: 'activity_code is empty' },
      { row: 2, message: 'period_type must be day, week or month, not "quarter"' },
      { row: 2, message: 'budget_value: enter a number of zero or more, e.g. 2500 or 1250.5' },
    ]);
  });
});
