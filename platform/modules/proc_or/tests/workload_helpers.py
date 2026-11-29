from modules.proc_or.contract import AssignmentRequest, Person, WorkItem


def item(item_id: str, effort_days: int) -> WorkItem:
    return WorkItem(id=item_id, effort_days=effort_days)


def person(person_id: str, capacity_days: int) -> Person:
    return Person(id=person_id, capacity_days=capacity_days)


def request(items: list[WorkItem], people: list[Person]) -> AssignmentRequest:
    return AssignmentRequest(items=items, people=people)
