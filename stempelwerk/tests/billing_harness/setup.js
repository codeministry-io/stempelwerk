// The desk's `__` returns the translated text with {0}, {1} … filled in. The tests run in English, so the
// stand-in only fills the placeholders, which is all the modules rely on.
globalThis.__ = (text, replacements = []) =>
	text.replace(/\{(\d+)\}/g, (whole, index) => (index in replacements ? String(replacements[index]) : whole));
