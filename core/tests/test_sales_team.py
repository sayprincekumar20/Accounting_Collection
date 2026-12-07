from app.domain.sales_team import apply_sales_team, members_of


def test_members_are_found_by_group_name_without_case():
    users = [{"id": "1", "full_name": "Ann Lee"}, {"id": "2", "full_name": "Bob Ray"}, {"id": "3"}]
    groups = {"1": ["sales team", "Other"], "2": ["Finance"], "3": ["Sales Team"]}
    assert members_of("Sales Team", users, groups) == [{"user_id": "1", "full_name": "Ann Lee"}]


def test_clients_whose_owner_is_not_a_member_are_marked_false():
    clients = [{"ar_owner": "Ann  Lee"}, {"ar_owner": "Bob Ray"}, {"ar_owner": ""}]
    apply_sales_team(clients, {"ann lee"})
    assert [c["sales_team"] for c in clients] == [True, False, None]


def test_unknown_team_never_excludes_anybody():
    clients = [{"ar_owner": "Bob Ray"}]
    apply_sales_team(clients, set())
    assert clients[0]["sales_team"] is None


def test_employee_owned_clients_are_flagged_whatever_the_team_says():
    clients = [{"ar_owner": "Mark Yap"}, {"ar_owner": "Ann Lee"}]
    apply_sales_team(clients, {"ann lee", "mark yap"}, "mark yap")
    assert [c["employee_account"] for c in clients] == [True, False]
    assert [c["sales_team"] for c in clients] == [True, True]


def test_jackson_lims_accounts_are_flagged_like_employee_accounts():
    clients = [
        {"ar_owner": "Ann Lee", "sales_person": "JACKSON LIM"},
        {"ar_owner": "Ann Lee", "sales_person": "Carla"},
    ]
    apply_sales_team(clients, {"ann lee"}, "mark yap")
    assert [c["employee_account"] for c in clients] == [True, False]
