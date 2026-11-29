"""The app's data model for places, plus the five new categories."""

# The order is the order on the screen. NEW ids: history, beaches, fastfood, bakeries, worship.
CATEGORIES = ('sights', 'museums', 'history', 'parks', 'beaches', 'family', 'coffee', 'restaurants',
              'fastfood', 'bakeries', 'bars', 'shopping', 'culture', 'worship')
NEW_CATEGORIES = ('history', 'beaches', 'fastfood', 'bakeries', 'worship')

# What belongs to a category: any one of these (key, value) pairs.
MATCHES = {
    'sights': {'tourism': ('attraction', 'viewpoint')},
    'museums': {'tourism': ('museum', 'gallery')},
    # In the app today these historic values are part of `sights`.
    'history': {'historic': ('monument', 'memorial', 'castle', 'ruins', 'archaeological_site', 'fort',
                             'city_gate', 'monastery', 'church')},
    'parks': {'leisure': ('park',)},
    'beaches': {'natural': ('beach',), 'leisure': ('beach_resort',)},
    'family': {'tourism': ('zoo', 'theme_park', 'aquarium'), 'leisure': ('playground',)},
    'coffee': {'amenity': ('cafe',)},
    'restaurants': {'amenity': ('restaurant',)},
    'fastfood': {'amenity': ('fast_food',)},
    'bakeries': {'shop': ('bakery',)},
    'bars': {'amenity': ('bar', 'pub')},
    'shopping': {'shop': ('mall', 'department_store'), 'amenity': ('marketplace',)},
    'culture': {'amenity': ('cinema', 'theatre')},
    'worship': {'amenity': ('place_of_worship',)},
}

# A thing with two tags goes to the more telling one (the app's order, with the new ids placed in it).
RECOGNITION_ORDER = ('museums', 'family', 'restaurants', 'coffee', 'bakeries', 'fastfood', 'bars', 'culture',
                     'shopping', 'beaches', 'parks', 'history', 'worship', 'sights')

# Per category: how many places with a Wikidata entry and how many others are kept (app: mapPlaces.ts).
KNOWN_LIMIT = 40
OTHER_LIMIT = 80
# Food and drink: people want what is close, so these keep the nearest KNOWN_LIMIT + OTHER_LIMIT places instead.
NEAREST_CATEGORIES = ('coffee', 'restaurants', 'fastfood', 'bakeries', 'bars')

# How far around the centre places are collected, by the kind of settlement (app: geocoding.ts).
RADIUS_BY_KIND = {'city': 5000, 'municipality': 4000, 'town': 3000, 'village': 2000, 'hamlet': 1500}
KIND_RANK = {kind: rank for rank, kind in enumerate(('city', 'town', 'municipality', 'village', 'hamlet'))}

POI_TAGS = tuple(sorted({(key, value) for rules in MATCHES.values() for key, values in rules.items() for value in values}))
PLACE_TAGS = tuple(('place', kind) for kind in RADIUS_BY_KIND)


def matches(category, tags):
    return any(tags.get(key) in values for key, values in MATCHES[category].items())


def recognise(tags):
    return next((category for category in RECOGNITION_ORDER if matches(category, tags)), None)
