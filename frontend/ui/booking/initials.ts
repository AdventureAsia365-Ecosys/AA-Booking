// ui/booking/initials.ts
// AA-683 avatar initials; AA-1200 (S300 Q10): letters only, so "Traveller (B2C history)" reads "TB", never "T(".

/** Up to two initials from the first letter of each of the first two words that hold a letter ("?" when none). */
export function initialsOf(name: string | null | undefined): string {
  const firsts: string[] = [];
  for (const word of (name || "").trim().split(/\s+/)) {
    const letter = word.match(/\p{L}/u);
    if (letter) firsts.push(letter[0].toLocaleUpperCase());
    if (firsts.length === 2) break;
  }
  return firsts.join("") || "?";
}
