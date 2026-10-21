// Pole odpowiedzi: romaji zamienia się na hiraganę w trakcie pisania ("motteiku" -> もっていく).
// Tabela sylab przychodzi z serwera (japanese_app/romaji.py), żeby była jedna dla całej aplikacji.
// Te same zasady co w Pythonie: podwojona spółgłoska -> っ, n przed spółgłoską -> ん,
// "nn" i "n'" -> ん, "-" -> ー. Japońska klawiatura (IME) działa bez zmian.

const VOWELS = new Set(['a', 'i', 'u', 'e', 'o']);

function romajiToKana(text, table, final = false) {
  const lower = text.toLowerCase();
  let out = '';
  let i = 0;
  while (i < lower.length) {
    const ch = lower[i];
    const next = lower[i + 1];
    if (!/[a-z'\-]/.test(ch)) {
      out += text[i];
      i += 1;
    } else if (ch === '-') {
      out += 'ー';
      i += 1;
    } else if (ch === "'") {
      i += 1;
    } else if (ch === 'n' && (next === 'n' || next === "'")) {
      // "nn" / "n'" -> ん (drugie n nie zaczyna sylaby: "konnichiwa" -> こんにちわ)
      const third = lower[i + 2];
      const keepSecond = next === 'n' && third !== undefined && (VOWELS.has(third) || third === 'y');
      out += 'ん';
      i += keepSecond ? 1 : 2;
    } else if (ch === 'n' && next === undefined) {
      out += final ? 'ん' : 'n';  // w trakcie pisania czekamy - może być "na", "ni"...
      i += 1;
    } else if (ch === 'n' && !VOWELS.has(next) && next !== 'y') {
      out += 'ん';
      i += 1;
    } else if (!VOWELS.has(ch) && ch !== 'n' && next === ch) {
      out += 'っ';
      i += 1;
    } else {
      let matched = false;
      for (const size of [3, 2, 1]) {
        const kana = table[lower.slice(i, i + size)];
        if (kana && i + size <= lower.length) {
          out += kana;
          i += size;
          matched = true;
          break;
        }
      }
      if (!matched) {  // niedokończona sylaba ("mo|t") zostaje na razie po łacinie
        out += text[i];
        i += 1;
      }
    }
  }
  return out;
}

function attachRomajiInput(input, table) {
  input.addEventListener('input', (event) => {
    if (event.isComposing) return;
    const converted = romajiToKana(input.value, table);
    if (converted !== input.value) {
      input.value = converted;
      input.setSelectionRange(converted.length, converted.length);
    }
  });
}
