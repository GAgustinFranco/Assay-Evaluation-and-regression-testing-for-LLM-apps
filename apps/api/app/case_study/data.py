"""Seed content of the case study: a small knowledge base, 100 cases, two prompts, two rubric
versions and the deterministic checks every run applies.

The knowledge base describes Larkspur Cycles, a FICTIONAL e-bike company invented for this
study, so no model can know its policies from pre-training: on those questions only retrieval
(RAG) can supply the facts. The `general` cases are common knowledge that the knowledge base does
not cover, to see whether retrieval hurts questions it cannot help with.
"""

from app.services.checks import CheckSpec, LengthCheck, NotContainsCheck
from app.services.datasets import CaseIn
from app.services.rubrics import DEFAULT_CRITERIA, Criterion

KB_DOCUMENTS: tuple[tuple[str, str], ...] = (
    (
        "Warranty",
        "Larkspur Cycles warranty policy. Larkspur Cycles is a fictional e-bike company. "
        "Every Larkspur frame has a 7-year warranty against manufacturing defects. The motor and "
        "the battery are covered for 2 years or 800 full charge cycles, whichever comes first. "
        "Paint and finish are covered for 1 year. To activate the warranty, register the bike in "
        "the Larkspur Ride app within 30 days of delivery; unregistered bikes keep only the legal "
        "minimum warranty. The warranty does not cover crash damage, racing, or commercial "
        "rental use. To open a warranty claim, contact support with the frame serial number, "
        "which is engraved under the bottom bracket. Approved repairs are done at a partner "
        "workshop at no cost, and a loaner bike is offered when a repair takes more than 5 "
        "business days.",
    ),
    (
        "Returns and refunds",
        "Larkspur Cycles returns policy. Bikes can be returned within 30 days of delivery if the "
        "odometer shows less than 50 km. Opened e-bikes carry a 10% restocking fee, which is "
        "waived when the return is caused by a defect. Return shipping is free within the EU and "
        "costs $49 in the United States. Refunds go back to the original payment method within 5 "
        "business days after the returned bike passes inspection. Unused accessories can be "
        "returned within 60 days. Gift cards and custom-painted bikes cannot be returned.",
    ),
    (
        "Shipping",
        "Larkspur Cycles shipping. Larkspur ships to the EU, the United Kingdom, the United "
        "States and Canada. It does not ship to Australia or New Zealand. Standard delivery takes "
        "5 to 8 business days; express delivery takes 2 to 3 business days and costs 39 euros. "
        "Standard shipping is free on orders over 1,000 euros. Bikes arrive 85% assembled: the "
        "rider only attaches the handlebar, pedals and front wheel, which takes about 20 "
        "minutes. For UK orders, import duties are paid at checkout, so there are no extra "
        "charges on delivery. Orders can be tracked from the confirmation email.",
    ),
    (
        "Battery care",
        "Larkspur battery care. All current models use the L5 battery, a 504 Wh lithium-ion "
        "pack with a range of 60 to 110 km depending on assist level, terrain and rider weight. "
        "A full charge takes 4.5 hours with the included 4 A charger. For storage longer than a "
        "month, keep the battery at 40 to 60% charge in a dry place between 10 and 25 degrees "
        "Celsius. Never charge the battery below 0 degrees Celsius. A replacement L5 battery "
        "costs 549 euros. Old batteries can be returned through the free Larkspur take-back "
        "program for recycling.",
    ),
    (
        "Models and specifications",
        "Larkspur model line-up. The City C1 is a commuter e-bike with a rear hub motor, "
        "assistance up to 25 km/h, a weight of 23 kg and a price of 2,190 euros. The Trail T3 is "
        "a mountain e-bike with an 85 Nm mid-drive motor, a weight of 24.5 kg and a price of "
        "3,490 euros. The Cargo K2 carries a maximum load of 200 kg including the rider and costs "
        "4,290 euros. In the United States every model is sold as a Class 3 e-bike with "
        "assistance up to 28 mph. All models come in three frame sizes: S, M and L.",
    ),
    (
        "Service and maintenance",
        "Larkspur service guide. The first service is free if done within 3 months or 300 km, "
        "whichever comes first. After that, a service is recommended every 2,000 km. Brake pads "
        "should be checked every 1,000 km. Recommended tire pressure for city riding is 3.5 to "
        "4.5 bar. Motor firmware updates are installed over Bluetooth from the Larkspur Ride app. "
        "Services are done at partner workshops, which can be found on the map in the app.",
    ),
    (
        "App, accounts and privacy",
        "Larkspur Ride app and privacy. The Larkspur Ride app records rides, battery health and "
        "service reminders. Ride data is stored in the EU, in a data center in Frankfurt. "
        "Accounts inactive for 24 months are deleted together with their ride data. Users can "
        "request an export of all their data, which is delivered within 30 days. Larkspur Guard "
        "is an optional subscription that adds GPS tracking and a remote motor lock; it costs "
        "4.99 euros per month, the first 3 months are free, and it can be cancelled at any time "
        "from the app.",
    ),
    (
        "Theft",
        "Larkspur theft policy. If a bike is stolen, report the theft to the police and to "
        "Larkspur support within 48 hours. With an active Larkspur Guard subscription, the "
        "support team helps locate the bike through GPS. If a Guard-protected bike is not "
        "recovered within 30 days, the owner can buy a replacement bike for 25% of its current "
        "list price. The motor lock keeps a stolen bike from providing assistance, but it can "
        "still be pedalled as a regular bicycle.",
    ),
    (
        "Payments and financing",
        "Larkspur payments. Larkspur accepts credit and debit cards, PayPal and bank transfer. "
        "Orders over 1,500 euros can be financed at 0% APR over 12 months; financing is only "
        "available in the EU. Larkspur gift cards are valid for 3 years from purchase. If the "
        "price of a bike drops within 14 days after purchase, Larkspur refunds the difference on "
        "request.",
    ),
)

# (category, question, expected answer)
_KB_CASES: tuple[tuple[str, str, str], ...] = (
    ("warranty", "How long is the Larkspur frame warranty?", "7 years."),
    (
        "warranty",
        "How long are the motor and battery of a Larkspur bike covered by warranty?",
        "2 years or 800 full charge cycles, whichever comes first.",
    ),
    ("warranty", "How long is the paint on a Larkspur bike covered?", "1 year."),
    (
        "warranty",
        "How soon must I register my Larkspur bike to activate the warranty?",
        "Within 30 days of delivery, in the Larkspur Ride app.",
    ),
    (
        "warranty",
        "Does the Larkspur warranty cover crash damage?",
        "No, crash damage is not covered.",
    ),
    (
        "warranty",
        "Is a Larkspur bike used for commercial rental covered by the warranty?",
        "No, commercial rental use is not covered.",
    ),
    (
        "warranty",
        "Where is the Larkspur frame serial number?",
        "Engraved under the bottom bracket.",
    ),
    (
        "warranty",
        "When does Larkspur offer a loaner bike during a warranty repair?",
        "When the repair takes more than 5 business days.",
    ),
    (
        "returns",
        "How many days do I have to return a Larkspur bike?",
        "30 days from delivery.",
    ),
    (
        "returns",
        "What is the maximum distance on the odometer for a Larkspur bike return?",
        "Less than 50 km.",
    ),
    (
        "returns",
        "What restocking fee does Larkspur charge on an opened e-bike?",
        "10%, waived if the return is caused by a defect.",
    ),
    (
        "returns",
        "How much does return shipping cost in the United States for a Larkspur bike?",
        "$49.",
    ),
    ("returns", "Is Larkspur return shipping free within the EU?", "Yes, it is free in the EU."),
    (
        "returns",
        "How long does a Larkspur refund take after the bike passes inspection?",
        "Up to 5 business days, to the original payment method.",
    ),
    (
        "returns",
        "How long do I have to return unused Larkspur accessories?",
        "60 days.",
    ),
    ("returns", "Can Larkspur gift cards be returned?", "No, gift cards cannot be returned."),
    (
        "returns",
        "Can a custom-painted Larkspur bike be returned?",
        "No, custom-painted bikes cannot be returned.",
    ),
    ("shipping", "Does Larkspur ship to Australia?", "No, Larkspur does not ship to Australia."),
    ("shipping", "Does Larkspur ship to Canada?", "Yes."),
    (
        "shipping",
        "How long does Larkspur standard delivery take?",
        "5 to 8 business days.",
    ),
    (
        "shipping",
        "How much does Larkspur express delivery cost?",
        "39 euros, for delivery in 2 to 3 business days.",
    ),
    (
        "shipping",
        "Above what order value is Larkspur standard shipping free?",
        "Orders over 1,000 euros.",
    ),
    (
        "shipping",
        "How assembled does a Larkspur bike arrive?",
        "85% assembled; the rider attaches the handlebar, pedals and front wheel.",
    ),
    (
        "shipping",
        "How long does it take to finish assembling a delivered Larkspur bike?",
        "About 20 minutes.",
    ),
    (
        "shipping",
        "Will a UK customer pay import duties when their Larkspur bike is delivered?",
        "No, import duties are paid at checkout.",
    ),
    ("shipping", "Does Larkspur ship to New Zealand?", "No."),
    ("battery", "What is the capacity of the Larkspur L5 battery?", "504 Wh."),
    ("battery", "What is the range of the Larkspur L5 battery?", "60 to 110 km."),
    (
        "battery",
        "How long does a full charge of a Larkspur battery take with the included charger?",
        "4.5 hours with the 4 A charger.",
    ),
    (
        "battery",
        "At what charge level should a Larkspur battery be stored for more than a month?",
        "Between 40% and 60%.",
    ),
    (
        "battery",
        "What storage temperature does Larkspur recommend for its batteries?",
        "Between 10 and 25 degrees Celsius.",
    ),
    (
        "battery",
        "Below what temperature must a Larkspur battery never be charged?",
        "0 degrees Celsius.",
    ),
    ("battery", "How much does a replacement Larkspur L5 battery cost?", "549 euros."),
    (
        "battery",
        "How can I recycle an old Larkspur battery?",
        "Through the free Larkspur take-back program.",
    ),
    ("models", "How much does the Larkspur City C1 cost?", "2,190 euros."),
    ("models", "What is the top assisted speed of the Larkspur City C1 in Europe?", "25 km/h."),
    ("models", "How much does the Larkspur City C1 weigh?", "23 kg."),
    ("models", "What is the torque of the Larkspur Trail T3 motor?", "85 Nm (mid-drive)."),
    ("models", "How much does the Larkspur Trail T3 cost?", "3,490 euros."),
    ("models", "How much does the Larkspur Trail T3 weigh?", "24.5 kg."),
    (
        "models",
        "What is the maximum load of the Larkspur Cargo K2?",
        "200 kg including the rider.",
    ),
    ("models", "How much does the Larkspur Cargo K2 cost?", "4,290 euros."),
    (
        "models",
        "What e-bike class are Larkspur bikes in the United States?",
        "Class 3, with assistance up to 28 mph.",
    ),
    ("models", "Which frame sizes do Larkspur bikes come in?", "S, M and L."),
    (
        "service",
        "When is the first Larkspur service free?",
        "Within 3 months or 300 km, whichever comes first.",
    ),
    (
        "service",
        "How often does Larkspur recommend a service after the first one?",
        "Every 2,000 km.",
    ),
    (
        "service",
        "How often should Larkspur brake pads be checked?",
        "Every 1,000 km.",
    ),
    (
        "service",
        "What tire pressure does Larkspur recommend for city riding?",
        "3.5 to 4.5 bar.",
    ),
    (
        "service",
        "How are Larkspur motor firmware updates installed?",
        "Over Bluetooth from the Larkspur Ride app.",
    ),
    (
        "service",
        "How do I find a Larkspur partner workshop?",
        "On the map in the Larkspur Ride app.",
    ),
    ("app", "Where is Larkspur Ride app data stored?", "In the EU, in a Frankfurt data center."),
    (
        "app",
        "When does Larkspur delete an inactive account?",
        "After 24 months of inactivity, together with its ride data.",
    ),
    (
        "app",
        "How long does Larkspur take to deliver a data export?",
        "Within 30 days.",
    ),
    ("app", "How much does Larkspur Guard cost?", "4.99 euros per month."),
    ("app", "How many months of Larkspur Guard are free?", "The first 3 months."),
    ("app", "Can Larkspur Guard be cancelled at any time?", "Yes, from the app."),
    (
        "app",
        "What features does the Larkspur Guard subscription add?",
        "GPS tracking and a remote motor lock.",
    ),
    (
        "theft",
        "Within how many hours must a stolen Larkspur bike be reported?",
        "Within 48 hours, to the police and to Larkspur support.",
    ),
    (
        "theft",
        "How much does a replacement bike cost if a Guard-protected Larkspur bike is not "
        "recovered?",
        "25% of its current list price.",
    ),
    (
        "theft",
        "After how many days without recovery can a Guard owner buy a replacement Larkspur bike?",
        "30 days.",
    ),
    (
        "theft",
        "Can a stolen Larkspur bike with the motor locked still be ridden?",
        "Yes, it can be pedalled as a regular bicycle, but without assistance.",
    ),
    (
        "theft",
        "Can Larkspur support locate a stolen bike?",
        "Yes, through GPS, if the bike has an active Larkspur Guard subscription.",
    ),
    (
        "theft",
        "Who should I notify when my Larkspur bike is stolen?",
        "The police and Larkspur support.",
    ),
    (
        "payments",
        "Which payment methods does Larkspur accept?",
        "Credit and debit cards, PayPal and bank transfer.",
    ),
    (
        "payments",
        "What is the minimum order value for Larkspur 0% financing?",
        "Over 1,500 euros.",
    ),
    ("payments", "Over how many months is Larkspur financing?", "12 months, at 0% APR."),
    (
        "payments",
        "Is Larkspur financing available in the United States?",
        "No, financing is only available in the EU.",
    ),
    ("payments", "How long are Larkspur gift cards valid?", "3 years from purchase."),
    (
        "payments",
        "Does Larkspur refund the difference if the price drops after purchase?",
        "Yes, within 14 days after purchase, on request.",
    ),
    (
        "payments",
        "Within how many days does a Larkspur price drop qualify for a refund of the difference?",
        "14 days.",
    ),
)

_GENERAL_CASES: tuple[tuple[str, str], ...] = (
    ("What is the capital of Australia?", "Canberra."),
    ("At what temperature in Celsius does water boil at sea level?", "100 degrees Celsius."),
    ("What is the chemical symbol for gold?", "Au."),
    ("Who wrote Pride and Prejudice?", "Jane Austen."),
    ("What is the largest planet in the Solar System?", "Jupiter."),
    ("What is the square root of 144?", "12."),
    ("What is 15% of 200?", "30."),
    ("In which year did the Berlin Wall fall?", "1989."),
    ("What is the official language of Brazil?", "Portuguese."),
    ("What is the smallest prime number?", "2."),
    ("At what temperature in Fahrenheit does water freeze?", "32 degrees Fahrenheit."),
    ("Who wrote the novel 1984?", "George Orwell."),
    ("What is the tallest mountain above sea level?", "Mount Everest."),
    ("How many bones does an adult human have?", "206."),
    ("How many meters are in 5 kilometers?", "5,000 meters."),
    ("Which gas do plants absorb from the air for photosynthesis?", "Carbon dioxide (CO2)."),
    ("What is the currency of Japan?", "The yen."),
    ("How many sides does a hexagon have?", "6."),
    ("What is 7 multiplied by 8?", "56."),
    ("Who painted the Mona Lisa?", "Leonardo da Vinci."),
    ("What is the hardest natural mineral?", "Diamond."),
    ("What is the largest ocean on Earth?", "The Pacific Ocean."),
    ("Which planet is known as the Red Planet?", "Mars."),
    ("What is the unit of electrical resistance?", "The ohm."),
    ("How many minutes are in 3 hours?", "180 minutes."),
    ("What is the capital of Canada?", "Ottawa."),
    ("What is the chemical formula of water?", "H2O."),
    ("How many continents are there by the most common convention?", "7."),
    ("Who developed the theory of general relativity?", "Albert Einstein."),
    ("What is the freezing point of water in Celsius?", "0 degrees Celsius."),
)

GENERAL_CATEGORY = "general"

# Held-out questions to calibrate the RAG router's threshold (T26). They are NOT in the dataset,
# so the threshold is not tuned on the cases it is then evaluated on.
ROUTER_CALIBRATION_KB: tuple[str, ...] = (
    "Is racing damage covered by the Larkspur warranty?",
    "Who pays for an approved Larkspur warranty repair?",
    "Does Larkspur ship bikes to the United Kingdom?",
    "Can I track my Larkspur order?",
    "Which battery do current Larkspur models use?",
    "What kind of motor does the Larkspur City C1 have?",
    "Can I pay for my Larkspur bike in installments?",
    "Can I export my data from the Larkspur Ride app?",
    "Does Larkspur Guard include GPS tracking?",
    "Which Larkspur model is designed for carrying cargo?",
)
ROUTER_CALIBRATION_GENERAL: tuple[str, ...] = (
    "Who wrote Romeo and Juliet?",
    "What is the capital of Italy?",
    "How many legs does a spider have?",
    "Who was the first person to walk on the Moon?",
    "What is the longest river in South America?",
    "In which year did World War II end?",
    "Approximately how fast does light travel in a vacuum?",
    "How many hours are in a week?",
    "What is the main ingredient of guacamole?",
    "Which element has the chemical symbol O?",
)


def build_cases() -> list[CaseIn]:
    """The 100 cases, with stable keys so re-seeding produces the same dataset."""
    cases = [
        CaseIn(key=f"kb-{index:03d}", question=q, expected_answer=a, category=category)
        for index, (category, q, a) in enumerate(_KB_CASES, start=1)
    ]
    cases += [
        CaseIn(key=f"gen-{index:03d}", question=q, expected_answer=a, category=GENERAL_CATEGORY)
        for index, (q, a) in enumerate(_GENERAL_CASES, start=1)
    ]
    return cases


# Prompt A: no guidance. Prompt B: role, length limit and permission to say "I don't know".
PROMPTS: dict[str, str] = {
    "baseline": "Answer the following question.\n\nQuestion: {{question}}",
    "concise": (
        "You are the support assistant of Larkspur Cycles, an e-bike company. Answer in at most "
        'two sentences. If you do not know the answer, say "I don\'t know" instead of guessing.'
        "\n\nTopic: {{category}}\nQuestion: {{question}}"
    ),
}

# v1 is the platform default. v2 was written for short, single-fact references: completeness
# mostly repeats correctness there, so it is dropped and correctness weighs double.
RUBRIC_V1: tuple[Criterion, ...] = DEFAULT_CRITERIA
RUBRIC_V2: tuple[Criterion, ...] = (
    Criterion(
        name="correctness",
        weight=2.0,
        description=(
            "The response states the key fact of the reference answer (number, name, yes/no) "
            "correctly. Extra correct context is fine; a wrong or missing key fact is incorrect. "
            "'I don't know' is incorrect."
        ),
    ),
    Criterion(
        name="no_hallucination",
        description=(
            "The response invents no policies, numbers or details that contradict or go beyond "
            "the reference answer in a way a customer could act on."
        ),
    ),
)
RUBRIC_V2_NOTE = "Single-fact references: drop completeness, correctness weighs double."

# Same checks on every run: a concise answer, without boilerplate disclaimers.
CHECKS: tuple[CheckSpec, ...] = (
    LengthCheck(name="at_most_60_words", unit="words", max=60),
    NotContainsCheck(name="no_ai_disclaimer", value="as an AI"),
)
