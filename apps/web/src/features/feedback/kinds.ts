/** How a kind of place reads (the kinds research scores by: app/planning/rules.py). */
const KINDS: Record<string, [one: string, many: string]> = {
  museum: ["museum", "museums"],
  gallery: ["gallery", "galleries"],
  viewpoint: ["viewpoint", "viewpoints"],
  zoo: ["zoo", "zoos"],
  aquarium: ["aquarium", "aquariums"],
  theme_park: ["theme park", "theme parks"],
  attraction: ["sight", "other sights"],
  monument: ["monument", "monuments"],
  castle: ["castle", "castles"],
  fort: ["fort", "forts"],
  palace: ["palace", "palaces"],
  ruins: ["ruin", "ruins"],
  archaeological_site: ["archaeological site", "archaeological sites"],
  city_gate: ["city gate", "city gates"],
  tomb: ["tomb", "tombs"],
  memorial: ["memorial", "memorials"],
  park: ["park", "parks"],
  garden: ["garden", "gardens"],
  nature_reserve: ["nature reserve", "nature reserves"],
  place_of_worship: ["place of worship", "places of worship"],
  marketplace: ["market", "markets"],
  mall: ["mall", "malls"],
  restaurant: ["restaurant", "restaurants"],
  cafe: ["café", "cafés"],
  fast_food: ["fast-food place", "fast-food places"],
  food_court: ["food court", "food courts"],
};

export function kindName(kind: string, count: number): string {
  const [one, many] = KINDS[kind] ?? [kind.replaceAll("_", " "), `${kind.replaceAll("_", " ")}s`];
  return count === 1 ? one : many;
}

/** "A, B and 2 more": the places behind a signal, newest first. */
export function placeList(names: string[], shown = 3): string {
  const listed = names.slice(0, shown);
  const more = names.length - listed.length;
  const parts = more > 0 ? [...listed, `${more} more`] : listed;
  return new Intl.ListFormat("en", { style: "long", type: "conjunction" }).format(parts);
}
