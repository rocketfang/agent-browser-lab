export const label = slot => slot.day + ' at ' + slot.time;
export const plan = (slot, name) => ({ id: slot.id, attendee: name, start: slot.day + 'T' + slot.time });
