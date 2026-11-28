function ical(value) {
  return String(value).replace(/\\/g,'\\\\').replace(/\r\n?|\n/g,'\\n').replace(/[,;]/g,'\\$&');
}

function fold(line) {
  const encoder = new TextEncoder();
  const parts = [];
  let part = '', size = 0;
  for(const char of line){
    const length = encoder.encode(char).length;
    if(size+length>75){parts.push(part);part=' ';size=1}
    part+=char;
    size+=length;
  }
  parts.push(part);
  return parts.join('\r\n');
}

function utc(date) {
  return date.toISOString().replace(/[-:]/g,'').replace(/\.\d{3}Z$/,'Z');
}

export function solutionText(item) {
  const refs = (item.answer?.sources||[]).map(source=>'- '+source.title+' · '+source.ref);
  return [
    '# РЕЗОН · SYNTHETIC',
    '',
    String(item.question||'Сохранённое решение'),
    '',
    String(item.answer?.text||''),
    '',
    ...(refs.length?['## Основания',...refs]:[]),
    '',
    'Версия корпуса: '+String(item.corpus_version||'—'),
    '',
  ].join('\n');
}

export function calendarFile(item, date, now = new Date()) {
  if(!Number.isFinite(date.getTime()) || date<=now)throw new Error('Выберите будущие дату и время.');
  const title = String(item.question||'Сохранённое решение').slice(0,120);
  return [
    'BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//Comorking Lab//REZON Beta//RU',
    'CALSCALE:GREGORIAN', 'BEGIN:VEVENT',
    'UID:'+ical(item.id)+'-'+utc(date)+'@rezon.comorking.pro',
    'DTSTAMP:'+utc(now), 'DTSTART:'+utc(date),
    'DTEND:'+utc(new Date(date.getTime()+15*60000)),
    'SUMMARY:'+ical('РЕЗОН: вернуться к решению'),
    'DESCRIPTION:'+ical('SYNTHETIC · '+title),
    'URL:https://rezon.comorking.pro/beta',
    'BEGIN:VALARM', 'TRIGGER:PT0M', 'ACTION:DISPLAY',
    'DESCRIPTION:'+ical('РЕЗОН: '+title),
    'END:VALARM', 'END:VEVENT', 'END:VCALENDAR', '',
  ].map(fold).join('\r\n');
}

export function download(name, contents, type) {
  const url = URL.createObjectURL(new Blob([contents],{type}));
  const link = document.createElement('a');
  link.href = url;
  link.download = name;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(()=>URL.revokeObjectURL(url),1000);
}
