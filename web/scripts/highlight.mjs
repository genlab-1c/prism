import { createHighlighter } from 'shiki';
const BSL_GRAMMAR = {
  name: 'bsl',
  scopeName: 'source.bsl',
  patterns: [
    { name: 'comment.line.double-slash.bsl', match: '//.*$' },
    { name: 'string.quoted.double.bsl', begin: '"', end: '"', patterns: [{ match: '""' }] },
    { name: 'constant.other.date.bsl', match: "'[^']*'" },
    { name: 'keyword.preprocessor.bsl', match: '(?i)(^\\s*#\\s*\\S+|&[A-Za-zА-Яа-яЁё]+)' },
    { name: 'constant.language.bsl', match: '(?i)(?<![\\p{L}\\d_])(Истина|Ложь|Неопределено|True|False|Undefined|NULL)(?![\\p{L}\\d_])' },
    { name: 'keyword.control.bsl', match: '(?i)(?<![\\p{L}\\d_])(Если|Тогда|ИначеЕсли|Иначе|КонецЕсли|Для|Каждого|Из|По|Цикл|КонецЦикла|Пока|Функция|КонецФункции|Процедура|КонецПроцедуры|Возврат|Перем|Новый|Прервать|Продолжить|Попытка|Исключение|КонецПопытки|ВызватьИсключение|Экспорт|Знач|If|Then|ElsIf|Else|EndIf|For|Each|In|To|Do|EndDo|While|Function|EndFunction|Procedure|EndProcedure|Return|Var|New|Break|Continue|Try|Except|EndTry|Raise|Export|Val)(?![\\p{L}\\d_])' },
    { name: 'keyword.operator.word.bsl', match: '(?i)(?<![\\p{L}\\d_])(И|Или|Не|And|Or|Not)(?![\\p{L}\\d_])' },
    { name: 'constant.numeric.bsl', match: '(?<![\\p{L}_])\\d+(?:\\.\\d+)?' },
  ],
};

const hl = await createHighlighter({ themes: ['github-dark', 'github-light'], langs: [BSL_GRAMMAR, 'yaml'] });
export const highlightAs = (code, lang) =>
  code ? hl.codeToHtml(code, { lang, themes: { dark: 'github-dark', light: 'github-light' }, defaultColor: false }) : '';
