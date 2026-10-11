# Passages are long single strings, so the line-length rule is off for this file.
# ruff: noqa: E501
"""Demo curriculum for seed_demo.

The same content as the frontend mock (frontend/src/mocks/data/curriculum.ts and scenarios.ts), so the app
looks the same in mock mode and against Django. The passages are original middle-school science text written
for the demo, modelled on the topics in TQA / CK-12.
"""

TQA_LICENSE = "CK-12 via TQA · CC BY-NC 3.0 (research use)"

TEXTBOOKS = [
    {
        "title": "Life Science",
        "subject": "Biology",
        "grade_level": 7,
        "source": "TQA",
        "license_note": TQA_LICENSE,
        "chapters": [
            {
                "title": "Cells: The Building Blocks of Life",
                "lessons": [
                    {
                        "title": "What Is a Cell?",
                        "chunks": [
                            "All living things are made of one or more cells. The cell is the smallest unit that can carry out all the processes of life, such as taking in nutrients, releasing energy, getting rid of wastes, and reproducing. Some organisms, like bacteria, are made of a single cell. Others, like humans and trees, are made of trillions of cells that work together.",
                            "Every cell is surrounded by a cell membrane, a thin flexible layer that controls what enters and leaves the cell. Inside the membrane is the cytoplasm, a jelly-like fluid where many chemical reactions take place. In plant and animal cells, the nucleus holds the cell's DNA, which carries the instructions for making proteins and for passing traits to new cells.",
                        ],
                    },
                    {
                        "title": "Cell Organelles",
                        "chunks": [
                            "Organelles are small structures inside a cell that each do a specific job. Mitochondria are the organelles where cellular respiration takes place. They break down glucose to release the energy the cell needs, which is why mitochondria are often called the powerhouses of the cell. Ribosomes are tiny organelles that build proteins.",
                            "Plant cells have three structures that animal cells do not have. A rigid cell wall outside the cell membrane gives the plant cell support and shape. Chloroplasts contain the green pigment chlorophyll and are where photosynthesis happens. A large central vacuole stores water and helps keep the plant cell firm.",
                        ],
                    },
                ],
            },
            {
                "title": "Photosynthesis and Cellular Respiration",
                "lessons": [
                    {
                        "title": "Photosynthesis",
                        "chunks": [
                            "Photosynthesis is the process plants, algae, and some bacteria use to make their own food. Using energy from sunlight, they combine carbon dioxide from the air and water from the soil to make glucose, a sugar that stores chemical energy. Oxygen is released as a by-product. Without sunlight, a plant cannot carry out photosynthesis and cannot make the food it needs to grow.",
                            "Photosynthesis takes place inside chloroplasts, mostly in the cells of leaves. Chlorophyll absorbs mainly red and blue light and reflects green light, which is why most leaves look green. The glucose made during photosynthesis can be used right away for energy, or stored as starch for later.",
                            "Plants do not get their food from the soil. Roots absorb water and small amounts of minerals, such as nitrogen and magnesium, which plants need to stay healthy. However, minerals are not food because they do not supply energy. The food a plant uses, glucose, is made in its leaves through photosynthesis.",
                        ],
                    },
                    {
                        "title": "Cellular Respiration",
                        "chunks": [
                            "Cellular respiration is the process cells use to release the energy stored in glucose. Glucose and oxygen react to produce carbon dioxide, water, and usable energy. This process takes place in the mitochondria. Both plants and animals carry out cellular respiration, because all living cells need a steady supply of energy.",
                        ],
                    },
                ],
            },
            {
                "title": "Ecosystems",
                "lessons": [
                    {
                        "title": "Food Chains and Food Webs",
                        "chunks": [
                            "A food chain shows how energy passes from one living thing to another. Producers, such as plants, make their own food using sunlight. Consumers get energy by eating other organisms. Decomposers, such as fungi and bacteria, break down dead organisms and return nutrients to the soil. Only about 10 percent of the energy at one level of a food chain is passed to the next level.",
                        ],
                    },
                ],
            },
        ],
        "glossary": [
            {
                "term": "cell membrane",
                "definition": "Thin, flexible layer that surrounds a cell and controls what enters and leaves it.",
                "lesson": "What Is a Cell?",
            },
            {
                "term": "chlorophyll",
                "definition": "Green pigment in chloroplasts that absorbs light energy for photosynthesis.",
                "lesson": "Photosynthesis",
            },
            {
                "term": "mitochondria",
                "definition": "Organelles where cellular respiration releases energy from glucose.",
                "lesson": "Cell Organelles",
            },
            {
                "term": "photosynthesis",
                "definition": "Process that uses light energy to make glucose from carbon dioxide and water.",
                "lesson": "Photosynthesis",
            },
            {
                "term": "producer",
                "definition": "Organism that makes its own food, usually using energy from sunlight.",
                "lesson": "Food Chains and Food Webs",
            },
        ],
        "suggested_questions": [
            ("Why do plants need sunlight?", "answered"),
            ("Why do plants get their food from the soil?", "misconception"),
            ("What do mitochondria do?", "repair"),
            ("What is the electron transport chain in photosynthesis?", "scope"),
            ("How does the stock market work?", "out_of_syllabus"),
        ],
    },
    {
        "title": "Earth Science",
        "subject": "Earth Science",
        "grade_level": 6,
        "source": "TQA",
        "license_note": TQA_LICENSE,
        "chapters": [
            {
                "title": "Earth, the Moon, and the Sun",
                "lessons": [
                    {
                        "title": "The Moon",
                        "chunks": [
                            "The Moon does not produce its own light. We can see the Moon because its surface reflects light from the Sun. The Moon is a rocky body with no liquid water and almost no atmosphere, so its surface is covered with craters made by objects that crashed into it over billions of years.",
                            "As the Moon orbits Earth, we see different amounts of its sunlit half. These changing shapes are called the phases of the Moon. One complete cycle of phases, from new moon to full moon and back, takes about 29.5 days. The phases are not caused by Earth's shadow; Earth's shadow falls on the Moon only during a lunar eclipse.",
                        ],
                    },
                    {
                        "title": "Seasons",
                        "chunks": [
                            "Earth has seasons because its axis is tilted about 23.5 degrees. As Earth orbits the Sun, the Northern Hemisphere is tilted toward the Sun for part of the year and away from it for another part. When a hemisphere is tilted toward the Sun, it receives more direct sunlight and longer days, so it has summer.",
                            "Seasons are not caused by changes in Earth's distance from the Sun. In fact, Earth is closest to the Sun in early January, which is winter in the Northern Hemisphere. Because of the tilt, the Northern and Southern Hemispheres always have opposite seasons.",
                        ],
                    },
                    {
                        "title": "Eclipses",
                        "chunks": [
                            "A lunar eclipse happens when Earth passes directly between the Sun and the Moon, so Earth's shadow falls on the Moon. A solar eclipse happens when the Moon passes between the Sun and Earth and blocks the Sun's light from reaching part of Earth. Eclipses do not happen every month because the Moon's orbit is tilted slightly compared with Earth's orbit.",
                        ],
                    },
                ],
            },
            {
                "title": "Weather and Water",
                "lessons": [
                    {
                        "title": "The Water Cycle",
                        "chunks": [
                            "The water cycle is the continuous movement of water on, above, and below Earth's surface. Energy from the Sun causes water in oceans, lakes, and rivers to evaporate and become water vapor. As the vapor rises and cools, it condenses into tiny droplets that form clouds. When the droplets grow heavy, they fall back to Earth as precipitation, such as rain or snow.",
                            "After precipitation reaches the ground, some water runs off into streams and rivers, some soaks into the ground to become groundwater, and some is taken up by plants. Plants release water vapor back into the air through their leaves in a process called transpiration.",
                        ],
                    },
                    {
                        "title": "Air Pressure and Wind",
                        "chunks": [
                            "Air pressure is the weight of the air pressing down on Earth's surface. Wind is the movement of air from an area of higher pressure to an area of lower pressure. Differences in air pressure are caused mainly by uneven heating of Earth's surface by the Sun.",
                        ],
                    },
                ],
            },
            {
                "title": "Rocks and Minerals",
                "lessons": [
                    {
                        "title": "The Rock Cycle",
                        "chunks": [
                            "There are three main types of rock. Igneous rock forms when melted rock, called magma or lava, cools and hardens. Sedimentary rock forms when layers of sediment are pressed and cemented together. Metamorphic rock forms when existing rock is changed by heat and pressure. Over long periods of time, any type of rock can be changed into another type through the rock cycle.",
                        ],
                    },
                ],
            },
        ],
        "glossary": [
            {
                "term": "axis",
                "definition": "Imaginary line through Earth's center around which Earth spins.",
                "lesson": "Seasons",
            },
            {
                "term": "condensation",
                "definition": "Change of water vapor into liquid water as it cools.",
                "lesson": "The Water Cycle",
            },
            {
                "term": "lunar eclipse",
                "definition": "Event in which Earth's shadow falls on the Moon.",
                "lesson": "Eclipses",
            },
            {
                "term": "phases of the Moon",
                "definition": "Changing shapes of the Moon's sunlit part as seen from Earth.",
                "lesson": "The Moon",
            },
            {
                "term": "precipitation",
                "definition": "Water that falls from clouds as rain, snow, sleet, or hail.",
                "lesson": "The Water Cycle",
            },
        ],
        "suggested_questions": [
            ("How do clouds form?", "answered"),
            ("Why does the Moon make its own light?", "misconception"),
            ("What causes the seasons on Earth?", "repair"),
            ("What causes earthquakes?", "out_of_syllabus"),
        ],
    },
    {
        "title": "Physical Science",
        "subject": "Physics & Chemistry",
        "grade_level": 8,
        "source": "TQA",
        "license_note": TQA_LICENSE,
        "chapters": [
            {
                "title": "Motion and Forces",
                "lessons": [
                    {
                        "title": "Gravity",
                        "chunks": [
                            "Gravity is a force of attraction between any two objects that have mass. Near Earth's surface, gravity pulls all objects downward with the same acceleration, about 9.8 meters per second every second. If there were no air, a heavy hammer and a light feather dropped together would hit the ground at the same time.",
                            "Heavier objects do not fall faster than lighter objects because of their weight. Objects sometimes fall at different speeds in everyday life because of air resistance, a force that pushes against moving objects. A flat sheet of paper falls slowly because air resistance acts on its large surface, but the same paper crumpled into a ball falls much faster.",
                        ],
                    },
                    {
                        "title": "Newton's Laws of Motion",
                        "chunks": [
                            "Newton's first law states that an object at rest stays at rest, and an object in motion keeps moving at the same speed and direction, unless an unbalanced force acts on it. Newton's second law states that the acceleration of an object depends on its mass and the net force acting on it. Newton's third law states that for every action force there is an equal and opposite reaction force.",
                        ],
                    },
                ],
            },
            {
                "title": "Matter",
                "lessons": [
                    {
                        "title": "States of Matter",
                        "chunks": [
                            "Matter commonly exists in three states: solid, liquid, and gas. In a solid, particles are packed tightly and vibrate in place, so a solid keeps its shape. In a liquid, particles are close together but can slide past one another, so a liquid takes the shape of its container. In a gas, particles are far apart and move freely, so a gas fills any container.",
                        ],
                    },
                    {
                        "title": "Density",
                        "chunks": [
                            "Density is the amount of mass in a given volume of a substance. An object floats in a liquid if it is less dense than that liquid. Ice is about 9 percent less dense than liquid water because water molecules form an open crystal pattern when they freeze. That is why ice floats on water.",
                            "Because ice floats, lakes and ponds freeze from the top down in winter. The layer of ice at the surface insulates the water below it and keeps it from freezing solid. This allows fish and other living things to survive the winter in the liquid water under the ice.",
                        ],
                    },
                ],
            },
            {
                "title": "Energy",
                "lessons": [
                    {
                        "title": "Forms of Energy",
                        "chunks": [
                            "Energy is the ability to do work or cause change. Kinetic energy is the energy of motion, and potential energy is stored energy that depends on an object's position or condition. Energy can change from one form to another, such as from chemical energy in food to kinetic energy in moving muscles, but energy is never created or destroyed.",
                        ],
                    },
                    {
                        "title": "Electric Circuits",
                        "chunks": [
                            "An electric current is the flow of electric charge. For current to flow, there must be a closed path called a circuit. In a series circuit, charge flows along a single path, so if one bulb burns out, all the bulbs go out. In a parallel circuit, charge can flow along more than one path, so the other bulbs stay lit.",
                        ],
                    },
                ],
            },
        ],
        "glossary": [
            {
                "term": "air resistance",
                "definition": "Force of air pushing against a moving object.",
                "lesson": "Gravity",
            },
            {
                "term": "density",
                "definition": "Amount of mass in a given volume of a substance.",
                "lesson": "Density",
            },
            {
                "term": "kinetic energy",
                "definition": "Energy an object has because it is moving.",
                "lesson": "Forms of Energy",
            },
            {
                "term": "parallel circuit",
                "definition": "Circuit with more than one path for electric current.",
                "lesson": "Electric Circuits",
            },
        ],
        "suggested_questions": [
            ("What is the difference between series and parallel circuits?", "answered"),
            ("Why do heavier objects fall faster?", "misconception"),
            ("Why does ice float, and what does that mean for lakes in winter?", "repair"),
            ("How does a nuclear reactor work?", "out_of_syllabus"),
        ],
    },
    {
        "title": "OpenBookQA Science Facts",
        "subject": "General Science",
        "grade_level": None,
        "source": "OpenBookQA",
        "license_note": "AllenAI OpenBookQA · Apache-2.0",
        "chapters": [
            {
                "title": "Core Science Facts",
                "lessons": [
                    {
                        "title": "Living Things and Energy",
                        "chunks": [
                            "A plant requires sunlight to grow. Sunlight is a source of energy for producers. Animals cannot make their own food and must eat other organisms to get energy. A predator is an animal that hunts other animals for food.",
                        ],
                    },
                    {
                        "title": "Forces and Materials",
                        "chunks": [
                            "Friction acts to slow down moving objects. A rough surface produces more friction than a smooth surface. Metal is a good conductor of heat and electricity, while wood and plastic are poor conductors.",
                        ],
                    },
                ],
            },
        ],
        "glossary": [
            {
                "term": "conductor",
                "definition": "Material that lets heat or electricity pass through it easily.",
            },
        ],
        "suggested_questions": [],
    },
    {
        "title": "SciQ Support Passages",
        "subject": "General Science",
        "grade_level": None,
        "source": "SciQ",
        "license_note": "AllenAI SciQ · CC BY-NC 3.0",
        "chapters": [
            {
                "title": "General Science",
                "lessons": [
                    {
                        "title": "Cell Division",
                        "chunks": [
                            "Mitosis is the process in which the nucleus of a cell divides into two nuclei, each with the same number of chromosomes as the parent cell. Mitosis is followed by cytokinesis, when the cytoplasm divides and two daughter cells are formed.",
                        ],
                    },
                    {
                        "title": "Erosion",
                        "chunks": [
                            "Erosion is the process by which weathered rock and soil are moved from one place to another by water, wind, ice, or gravity. Moving water is the most important agent of erosion on Earth's surface.",
                        ],
                    },
                ],
            },
        ],
        "glossary": [
            {
                "term": "erosion",
                "definition": "Movement of weathered rock and soil by water, wind, ice, or gravity.",
            },
        ],
        "suggested_questions": [],
    },
]

# Corpus versions from the mock. They start as drafts: the index build arrives in Phase 4.
CORPUS_VERSIONS = [
    {"name": "TQA full · v1", "sources": ["TQA"], "held_out_percent": 0},
    {"name": "TQA S4 hold-out 10% · v1", "sources": ["TQA"], "held_out_percent": 10},
    {"name": "OpenBookQA facts · v1", "sources": ["OpenBookQA"], "held_out_percent": 0},
    {"name": "SciQ support · v1", "sources": ["SciQ"], "held_out_percent": 0},
]
