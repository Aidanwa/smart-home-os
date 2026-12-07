import { Trash2 } from 'lucide-react';
import type { AttributeMap, CalendarOption, ConditionOp, LeafCondition, PersonOption, RoomOption, TempUnit } from './types';
import { describeCalendarCondition, describeHealthCondition, describeHolidayCondition, describeTodoCondition, HEALTH_MEASURE_GOAL, HEALTH_MEASURE_TEXT, OP_TEXT, TODO_MEASURE_TEXT, type HealthMeasure, type TodoMeasure } from './types';
import { NumberField } from './NumberField';
import { CurrentReading, DeviceAttributePicker, OpSelect, ValueInput } from './DeviceFields';
import { defaultComparison, findInfo, opsFor } from './fieldLogic';
import { DayChips, EventFilter, MinutesField, OccupiedChoice, PresenceChoice, RoomPicker, WhoPicker } from './TriggerFields';
import { card, chip, iconBtn, input } from './styles';

const TITLES: Record<LeafCondition['type'], string> = {
  time_window: 'Between times', days: 'On days', device: 'Device reading', sun: 'Sun', room: 'Room occupancy', presence: 'Home / away',
  health: 'My health', calendar: 'My calendar', holiday: 'Public holiday', todo: 'My to-do list',
};

export function ConditionRow({ condition, onChange, onRemove, attributes, tempUnit, rooms = [], people = [], householdVisible = true, calendars = [] }: {
  condition: LeafCondition;
  onChange: (c: LeafCondition) => void;
  onRemove: () => void;
  attributes: AttributeMap;
  tempUnit: TempUnit;
  rooms?: RoomOption[];
  people?: PersonOption[];
  householdVisible?: boolean;
  calendars?: CalendarOption[];
}) {
  return (
    <div className={card}>
      <div className="flex items-center justify-between">
        <span className="text-xs uppercase tracking-wider text-neutral-500">{TITLES[condition.type]}</span>
        <button type="button" className={`${iconBtn} hover:text-red-400`} onClick={onRemove} aria-label="Remove"><Trash2 size={16} /></button>
      </div>
      <Fields condition={condition} onChange={onChange} attributes={attributes} tempUnit={tempUnit} rooms={rooms} people={people} householdVisible={householdVisible} calendars={calendars} />
    </div>
  );
}

function Fields({ condition: c, onChange, attributes, tempUnit, rooms, people, householdVisible, calendars }: { condition: LeafCondition; onChange: (c: LeafCondition) => void; attributes: AttributeMap; tempUnit: TempUnit; rooms: RoomOption[]; people: PersonOption[]; householdVisible: boolean; calendars: CalendarOption[] }) {
  if (c.type === 'calendar') {
    return (
      <>
        <div className="flex flex-wrap gap-2">
          <div className="flex gap-1.5">
            {([[true, 'There’s'], [false, 'There’s no']] as const).map(([has, text]) => (
              <button key={text} type="button" className={chip(c.has === has)} onClick={() => onChange({ ...c, has })}>{text}</button>
            ))}
          </div>
          <select className={`${input} w-36`} value={c.when} aria-label="When" onChange={e => onChange({ ...c, when: e.target.value as typeof c.when })}>
            <option value="now">event right now</option>
            <option value="today">event today</option>
            <option value="tomorrow">event tomorrow</option>
          </select>
        </div>
        <EventFilter value={c} calendars={calendars} onChange={v => onChange({ ...c, ...v })} />
        <p className="text-xs text-neutral-500">{describeCalendarCondition(c, calendars)}. Uses only your own calendar.</p>
      </>
    );
  }
  if (c.type === 'holiday') {
    return (
      <>
        <div className="flex flex-wrap gap-2">
          <select className={`${input} w-32`} value={c.when} aria-label="When" onChange={e => onChange({ ...c, when: e.target.value as typeof c.when })}>
            <option value="today">Today</option>
            <option value="tomorrow">Tomorrow</option>
          </select>
          <div className="flex gap-1.5">
            {([[true, 'is a holiday'], [false, 'isn’t a holiday']] as const).map(([is_holiday, text]) => (
              <button key={text} type="button" className={chip(c.is_holiday === is_holiday)} onClick={() => onChange({ ...c, is_holiday })}>{text}</button>
            ))}
          </div>
        </div>
        <div className="grid grid-cols-2 gap-2">
          <input className={input} maxLength={3} aria-label="Country code" placeholder="Country, e.g. US" value={c.country}
            onChange={e => onChange({ ...c, country: e.target.value.toUpperCase().replace(/[^A-Z]/g, '') })} />
          <input className={input} maxLength={10} aria-label="State or region" placeholder="State (optional), e.g. NY" value={c.subdiv ?? ''}
            onChange={e => onChange({ ...c, subdiv: e.target.value.trim() ? e.target.value.toUpperCase() : null })} />
        </div>
        <p className="text-xs text-neutral-500">{describeHolidayCondition(c)}. Public holidays from an offline list; with a state, its own holidays count too.</p>
      </>
    );
  }
  if (c.type === 'room') {
    return (
      <>
        <RoomPicker rooms={rooms} room={c.room} onPick={room => onChange({ ...c, room })} />
        <OccupiedChoice state={c.state} onChange={state => onChange({ ...c, state })} />
        <MinutesField text="And has been for at least" seconds={c.for_s} onChange={for_s => onChange({ ...c, for_s })} />
      </>
    );
  }
  if (c.type === 'presence') {
    return (
      <>
        <WhoPicker people={people} who={c.who} householdVisible={householdVisible} onPick={who => onChange({ ...c, who })} />
        <PresenceChoice who={c.who} state={c.state} people={people} asCondition onChange={state => onChange({ ...c, state })} />
        <MinutesField text="And has been for at least" seconds={c.for_s} onChange={for_s => onChange({ ...c, for_s })} />
      </>
    );
  }
  if (c.type === 'todo') {
    const ops: ConditionOp[] = ['gt', 'gte', 'lt', 'lte', 'eq'];
    return (
      <>
        <select className={input} value={c.measure} aria-label="Measure" onChange={e => onChange({ ...c, measure: e.target.value as TodoMeasure })}>
          {(Object.keys(TODO_MEASURE_TEXT) as TodoMeasure[]).map(m => <option key={m} value={m}>My {TODO_MEASURE_TEXT[m]}</option>)}
        </select>
        <div className="grid grid-cols-2 gap-2">
          <select className={input} value={c.op} aria-label="Comparison" onChange={e => onChange({ ...c, op: e.target.value as ConditionOp })}>
            {ops.map(o => <option key={o} value={o}>{OP_TEXT[o]}</option>)}
          </select>
          <NumberField value={c.value} min={0} max={10_000} className={input} ariaLabel="Value" onChange={value => onChange({ ...c, value })} />
        </div>
        <p className="text-xs text-neutral-500">{describeTodoCondition(c)}. Uses only your own to-do list.</p>
      </>
    );
  }
  if (c.type === 'health') {
    const ops: ConditionOp[] = ['lt', 'lte', 'gte', 'gt', 'eq'];
    const canGoal = !!HEALTH_MEASURE_GOAL[c.measure];
    return (
      <>
        <select className={input} value={c.measure} aria-label="Measure"
          onChange={e => { const measure = e.target.value as HealthMeasure; onChange({ ...c, measure, value: c.value === null && !HEALTH_MEASURE_GOAL[measure] ? 0 : c.value }); }}>
          {(Object.keys(HEALTH_MEASURE_TEXT) as HealthMeasure[]).map(m => <option key={m} value={m}>My {HEALTH_MEASURE_TEXT[m]}</option>)}
        </select>
        <div className="grid grid-cols-2 gap-2">
          <select className={input} value={c.op} aria-label="Comparison" onChange={e => onChange({ ...c, op: e.target.value as ConditionOp })}>
            {ops.map(o => <option key={o} value={o}>{OP_TEXT[o]}</option>)}
          </select>
          {canGoal ? (
            <select className={input} aria-label="Compared with" value={c.value === null ? 'goal' : 'number'}
              onChange={e => onChange({ ...c, value: e.target.value === 'goal' ? null : 0 })}>
              <option value="goal">my goal</option><option value="number">a number</option>
            </select>
          ) : null}
        </div>
        {c.value !== null && (
          <NumberField value={c.value} min={0} max={1_000_000} className={input} ariaLabel="Value" onChange={value => onChange({ ...c, value })} />
        )}
        <p className="text-xs text-neutral-500">{describeHealthCondition(c)}. Uses only your own health data, which only you can see.</p>
      </>
    );
  }
  if (c.type === 'time_window') {
    return (
      <div className="flex flex-wrap items-center gap-2 text-sm text-neutral-400">
        after
        <input type="time" className={`${input} w-32`} value={c.after} onChange={e => e.target.value && onChange({ ...c, after: e.target.value.slice(0, 5) })} />
        and before
        <input type="time" className={`${input} w-32`} value={c.before} onChange={e => e.target.value && onChange({ ...c, before: e.target.value.slice(0, 5) })} />
        {c.before < c.after && <p className="w-full text-xs text-neutral-600">Overnight: wraps past midnight.</p>}
      </div>
    );
  }
  if (c.type === 'days') {
    return <DayChips days={c.days} allowNull={false} onChange={days => days && onChange({ ...c, days })} />;
  }
  if (c.type === 'sun') {
    return (
      <div className="flex gap-1.5">
        {(['down', 'up'] as const).map(s => (
          <button key={s} type="button" className={chip(c.state === s)} onClick={() => onChange({ ...c, state: s })}>
            {s === 'down' ? "It's dark (sun down)" : "It's light (sun up)"}
          </button>
        ))}
      </div>
    );
  }
  const info = findInfo(attributes, c.device, c.attribute);
  const ops = opsFor(info, c.attribute, false) as ConditionOp[];
  return (
    <>
      <DeviceAttributePicker attributes={attributes} device={c.device} attribute={c.attribute} onPick={(device, attribute) => {
        const d = defaultComparison(findInfo(attributes, device, attribute), attribute, attributes[device]?.current?.[attribute]);
        onChange({ ...c, device, attribute, op: (d.op === 'changes' ? 'eq' : d.op) as ConditionOp, value: d.value });
      }} />
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
        <OpSelect ops={ops} op={c.op} attribute={c.attribute} onChange={op => {
          const numeric = ['gt', 'gte', 'lt', 'lte'].includes(op);
          onChange({ ...c, op: op as ConditionOp, value: numeric && typeof c.value !== 'number' ? 0 : c.value });
        }} />
        <ValueInput info={info} attribute={c.attribute} value={c.value} tempUnit={tempUnit} onChange={value => onChange({ ...c, value })} />
      </div>
      <CurrentReading attributes={attributes} device={c.device} attribute={c.attribute} tempUnit={tempUnit} />
    </>
  );
}
