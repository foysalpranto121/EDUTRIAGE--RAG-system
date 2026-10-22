"""Write cases.json: the fixed AlignScore parity cases (original text written for this validation).

Run once with any Python 3.9+; the output is committed and never regenerated between a reference
export and its local validation.
"""

import json
from pathlib import Path

SOURCE = "EduTriage AlignScore parity fixture: original text written for this validation (2026-10-22)"

ECOSYSTEMS = (
    "An ecosystem is made up of all the living things in an area together with the nonliving parts of "
    "their environment, such as water, soil, air and sunlight. Living things in an ecosystem depend on one "
    "another and on their surroundings. Energy enters most ecosystems as sunlight. Green plants, algae and "
    "some bacteria capture this energy during photosynthesis and store it in sugar. Because they make their "
    "own food, these organisms are called producers. Animals cannot make their own food, so they must eat "
    "other organisms. They are called consumers. A rabbit that eats grass is a primary consumer. A fox that "
    "eats the rabbit is a secondary consumer. Some animals, such as bears, eat both plants and animals and "
    "are called omnivores. When plants and animals die, decomposers such as fungi, worms and many bacteria "
    "break down their remains. Decomposers return nutrients like nitrogen and phosphorus to the soil, where "
    "plants can use them again. Without decomposers, dead material would pile up and nutrients would stay "
    "locked away.\n\n"
    "A food chain shows one path that energy takes through an ecosystem. For example, energy passes from "
    "grass to a grasshopper, from the grasshopper to a frog, and from the frog to a snake. Most ecosystems "
    "contain many overlapping food chains. Together they form a food web. A food web gives a more complete "
    "picture, because most animals eat more than one kind of food and are eaten by more than one kind of "
    "predator.\n\n"
    "Each step in a food chain is called a trophic level. Only about ten percent of the energy at one "
    "trophic level is passed on to the next level. The rest is used for life processes such as movement, "
    "growth and keeping warm, and much of it is lost as heat. This is why food chains rarely have more than "
    "four or five levels. It also explains why there are far more plants than plant eaters in a healthy "
    "ecosystem, and far more plant eaters than meat eaters. Scientists often draw this pattern as an energy "
    "pyramid, with producers forming the wide base and top predators at the narrow tip.\n\n"
    "Ecosystems can change over time. A forest fire, a flood or the arrival of a new species can upset the "
    "balance between populations. If wolves disappear from an area, for instance, the number of deer may "
    "grow quickly. The deer may then eat so many young trees that the forest begins to shrink. When wolves "
    "return, the deer population falls again and the forest can recover. Changes like these show how "
    "closely the members of an ecosystem are linked. Protecting one species often helps protect many "
    "others that share its home."
)

WATER_CYCLE = (
    "Water on Earth is always moving in a process called the water cycle. The Sun heats water in oceans, "
    "lakes and rivers, and some of it changes into an invisible gas called water vapor. This change is "
    "called evaporation. Plants also release water vapor from tiny openings in their leaves, a process "
    "known as transpiration. As warm, moist air rises, it cools. Cool air cannot hold as much water vapor "
    "as warm air, so some of the vapor condenses into tiny droplets of liquid water. Billions of these "
    "droplets gather around specks of dust to form clouds. When the droplets join together and grow too "
    "heavy to stay in the air, they fall to the ground as precipitation. Precipitation can be rain, snow, "
    "sleet or hail, depending on the temperature of the air it falls through."
)

WATER_PATHS = (
    "After precipitation reaches the ground, it can follow several paths. Some water flows over the "
    "surface as runoff and collects in streams, rivers and eventually the ocean. Some soaks into the soil "
    "and moves down through cracks and spaces in rock, where it becomes groundwater. Groundwater can stay "
    "underground for thousands of years before it returns to the surface through springs or is pumped up "
    "through wells. In cold places, water can also be stored for a long time as ice in glaciers and ice "
    "sheets. About ninety-seven percent of Earth's water is salt water in the oceans. Most of the fresh "
    "water is frozen in ice, so only a small fraction is easy for people to use.\n\n"
    "The water cycle has no beginning or end. The same water has been moving through it for billions of "
    "years. The cycle also moves heat around the planet, because evaporation absorbs energy and "
    "condensation releases it. In this way the water cycle helps shape weather and climate all over the "
    "world."
)

PHOTOSYNTHESIS = (
    "Plants make their own food through photosynthesis. During photosynthesis, they use sunlight, water "
    "and carbon dioxide to make sugar and release oxygen."
)

CASES = [
    ("short-supported", PHOTOSYNTHESIS, "Plants use sunlight to make their own food.", ["short"]),
    (
        "short-contradiction",
        PHOTOSYNTHESIS,
        "Plants take in oxygen and release carbon dioxide during photosynthesis.",
        ["short", "contradiction"],
    ),
    (
        "short-unrelated",
        "A magnet has a north pole and a south pole. Opposite poles attract each other, while like poles "
        "push each other away.",
        "Volcanoes form where molten rock reaches the surface.",
        ["short"],
    ),
    (
        "short-number-contradiction",
        "The Moon orbits Earth about once every 27 days. As it moves, the part of its sunlit side that we "
        "can see changes, which causes the phases of the Moon.",
        "It takes the Moon a full year to travel around Earth.",
        ["short", "contradiction"],
    ),
    (
        "abbreviation-supported",
        "Dr. Rivera's class measured the boiling point of water at approx. 100 °C, i.e. the temperature at "
        "which water boils at sea level. The U.S. Geological Survey lists the same value. At higher "
        "altitudes, e.g. in the mountains, water boils at a lower temperature.",
        "At sea level, water boils at about 100 °C.",
        ["abbreviation", "short"],
    ),
    (
        "abbreviation-multi-sentence",
        "DNA, i.e. deoxyribonucleic acid, carries the genetic instructions of a cell. In plants and animals "
        "it is found mainly in the nucleus. Mr. Okafor's students extracted DNA from strawberries, e.g. by "
        "crushing the fruit with soap and salt.",
        "DNA carries a cell's genetic instructions. In animals it is kept mainly in the cell membrane.",
        ["abbreviation", "multi_sentence_claim", "contradiction"],
    ),
    (
        "multi-sentence-supported",
        WATER_CYCLE,
        "The Sun heats water so that it evaporates. The water vapor later cools and condenses into clouds. "
        "Heavy droplets fall to the ground as precipitation.",
        ["multi_sentence_claim"],
    ),
    (
        "long-supported",
        ECOSYSTEMS,
        "Decomposers return nutrients to the soil so plants can use them again.",
        ["long_context"],
    ),
    (
        "long-contradiction",
        ECOSYSTEMS,
        "About ninety percent of the energy at one trophic level is passed on to the next level.",
        ["long_context", "contradiction"],
    ),
    (
        "long-three-chunks-multi-sentence",
        ECOSYSTEMS + "\n\n" + WATER_CYCLE + "\n\n" + WATER_PATHS,
        "Most of Earth's fresh water is frozen in ice. Groundwater can stay underground for thousands of "
        "years.",
        ["long_context", "multi_sentence_claim"],
    ),
    (
        "long-partly-supported",
        ECOSYSTEMS,
        "When wolves disappear, deer numbers may grow quickly. Wolves are the main producers in a forest "
        "ecosystem.",
        ["long_context", "multi_sentence_claim", "contradiction"],
    ),
]


def main():
    cases = [
        {"id": identifier, "context": context, "claim": claim, "case_kinds": kinds, "source": SOURCE}
        for identifier, context, claim, kinds in CASES
    ]
    for case in cases:
        if "long_context" in case["case_kinds"] and len(case["context"].split()) <= 350:
            raise SystemExit(f"{case['id']} is not longer than 350 words")
    target = Path(__file__).with_name("cases.json")
    payload = json.dumps({"schema_version": 1, "cases": cases}, indent=2, ensure_ascii=False)
    target.write_text(payload + "\n", encoding="utf-8")
    print(f"{len(cases)} cases -> {target}")
    for case in cases:
        print(f"  {case['id']}: {len(case['context'].split())} context words")


if __name__ == "__main__":
    main()
