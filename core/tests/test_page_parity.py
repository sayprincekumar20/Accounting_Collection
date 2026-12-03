from app.tools.page_parity import approvals_carry, as_n8n_shape, sections


def row(cid, overdue, current=0, ids="1", sales=True, internal=False):
    return {
        "client_id": cid, "client_name": cid.split("___")[0], "status": "ACTIVE",
        "collection_amount": overdue + current, "overdue_total": overdue, "current_total": current,
        "branch_customer_ids": ids, "sales_team": sales, "internal_account": internal,
    }  # fmt: skip


def test_sections_count_clients_and_money():
    rows = [
        row("A___x", 10),
        row("B___x", 0, 5),
        row("C___x", 7, sales=False),
        row("D___x", 3, ids="1,2,3,4,5"),
    ]
    out = sections(rows, "2026-12-03")
    assert out["clients"] == 4
    assert out["sections"]["approve: overdue"] == {"clients": 1, "total": 10.0, "overdue": 10.0}
    assert out["sections"]["approve: current only"]["clients"] == 1
    assert out["sections"]["not contacted: owner not in Sales Team or internal"]["clients"] == 1
    assert out["sections"]["5+ branches: PDF only"]["clients"] == 1


def test_backend_branch_ids_list_is_turned_into_the_n8n_shape():
    assert as_n8n_shape([{"branch_customer_ids": ["1", "2"]}])[0]["branch_customer_ids"] == "1,2"


def test_approvals_for_a_company_that_vanished_are_reported():
    approvals = [
        {"client_id": "ACME___a@b.co", "client_name": "Acme", "approved": "true"},
        {"client_id": "GONE___x", "client_name": "Gone Corp", "approved": True},
        {"client_id": "NO___x", "client_name": "No", "approved": "false"},
    ]
    out = approvals_carry(approvals, [{"client_id": "ACME___phone"}])
    assert out["approved_companies_n8n"] == 2 and out["no_longer_a_company"] == 1
    assert out["examples_no_longer_a_company"] == ["Gone Corp"]
