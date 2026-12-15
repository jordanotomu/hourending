export const ZONES: [string, string][] = [
  ["NCENT", "North Central: Dallas, Fort Worth, Waco"],
  ["COAST", "Coast: Houston, Galveston, Victoria"],
  ["SCENT", "South Central: San Antonio, Austin"],
  ["FWEST", "Far West: Midland, Odessa, Pecos"],
  ["SOUTH", "South: Corpus Christi, McAllen, Laredo"],
  ["EAST", "East: Tyler, Lufkin"],
  ["WEST", "West: Abilene, San Angelo"],
  ["NORTH", "North: Wichita Falls, Paris"],
];

export const shortZone = (id: string): string =>
  (ZONES.find(([z]) => z === id)?.[1] ?? id).split(":")[0] ?? id;
