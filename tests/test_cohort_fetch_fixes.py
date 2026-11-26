import unittest

from uma_legacy_linker.uma_moe import UmaMoeApiClient, UmaMoeError


class CohortFetchFixTests(unittest.TestCase):
    @staticmethod
    def _item(identity: int) -> dict[str, object]:
        return {"inheritance": {"inheritance_id": identity}}

    def test_broad_cohort_fills_unique_budget_after_overlap(self) -> None:
        class Client(UmaMoeApiClient):
            def search(self, *, filters=None, limit=100, page=0):  # type: ignore[override]
                if (filters or {}).get("cohort") == "target":
                    rows = [self._item(i) for i in range(page * limit, min((page + 1) * limit, 4))]
                else:
                    pages = [[0, 1], [2, 3], [4, 5], [6, 7]]
                    rows = [self._item(i) for i in pages[page]]
                return {"items": rows, "total_pages": 4}, {"page": page}

            _item = staticmethod(CohortFetchFixTests._item)

        client = Client("https://example.invalid/api")
        payload, operation = client.search_many_planned(
            retrieval_plan={"cohorts": [
                {"name": "distance", "kind": "distance", "share": 0.5, "filters": {"cohort": "target"}},
                {"name": "broad", "kind": "broad", "share": 0.5, "filters": {"cohort": "broad"}},
            ]}, desired_candidates=8, page_size=2,
        )
        self.assertEqual(len(payload["items"]), 8)
        self.assertEqual(operation["strategies"][-1]["unique_added"], 4)
        self.assertLessEqual(operation["strategies"][-1]["operation"]["page_count"], 4)

    def test_search_many_returns_pages_before_pagination_error(self) -> None:
        class Client(UmaMoeApiClient):
            def search(self, *, filters=None, limit=100, page=0):  # type: ignore[override]
                if page == 1:
                    raise UmaMoeError("page failed")
                return {"items": [CohortFetchFixTests._item(i) for i in range(2)]}, {"page": page}

        payload, operation = Client("https://example.invalid/api").search_many(desired_candidates=4, page_size=2)
        self.assertEqual(len(payload["items"]), 2)
        self.assertEqual(payload["partial_error"], "page failed")
        self.assertEqual(operation["partial_error"], "page failed")

    def test_targeted_failure_keeps_partial_pages_and_broad_fills(self) -> None:
        class Client(UmaMoeApiClient):
            def search(self, *, filters=None, limit=100, page=0):  # type: ignore[override]
                if (filters or {}).get("cohort") == "target":
                    if page == 1:
                        raise UmaMoeError("target interrupted")
                    return {"items": [CohortFetchFixTests._item(i) for i in range(limit)]}, {"page": page}
                return {"items": [CohortFetchFixTests._item(100 + page * limit + i) for i in range(limit)]}, {"page": page}

        payload, operation = Client("https://example.invalid/api").search_many_planned(
            retrieval_plan={"cohorts": [
                {"name": "distance", "kind": "distance", "share": 0.5, "filters": {"cohort": "target"}},
                {"name": "broad", "kind": "broad", "share": 0.5, "filters": {"cohort": "broad"}},
            ]}, desired_candidates=8, page_size=2,
        )
        self.assertEqual(len(payload["items"]), 8)
        self.assertEqual(operation["strategies"][0]["outcome"], "partial")
        self.assertEqual(operation["strategies"][0]["partial_error"], "target interrupted")

    def test_broad_page_zero_error_raises_without_candidates(self) -> None:
        class Client(UmaMoeApiClient):
            def search(self, *, filters=None, limit=100, page=0):  # type: ignore[override]
                raise UmaMoeError("network down")

        with self.assertRaisesRegex(UmaMoeError, "network down"):
            Client("https://example.invalid/api").search_many_planned(
                retrieval_plan={"cohorts": [{"name": "broad", "kind": "broad", "share": 1}]},
                desired_candidates=4, page_size=2,
            )

    def test_broad_failure_keeps_targeted_results_and_marks_degraded(self) -> None:
        class Client(UmaMoeApiClient):
            def search(self, *, filters=None, limit=100, page=0):  # type: ignore[override]
                if (filters or {}).get("cohort") == "target":
                    return {"items": [CohortFetchFixTests._item(i) for i in range(4)]}, {"page": page}
                if page == 0 or page == 3:
                    raise UmaMoeError("network down")
                return {"items": [CohortFetchFixTests._item(10 + page)]}, {"page": page}

        plan = {"cohorts": [
            {"name": "distance", "kind": "distance", "share": 0.5, "filters": {"cohort": "target"}},
            {"name": "broad", "kind": "broad", "share": 0.5},
        ]}
        for fail_page in (0, 3):
            class PageClient(Client):
                def search(self, *, filters=None, limit=100, page=0):  # type: ignore[override]
                    if (filters or {}).get("cohort") != "target" and page == fail_page:
                        raise UmaMoeError("network down")
                    return super().search(filters=filters, limit=limit, page=page)
            payload, operation = PageClient("https://example.invalid/api").search_many_planned(
                retrieval_plan=plan, desired_candidates=8, page_size=1,
            )
            self.assertEqual(len(payload["items"]), 4)
            self.assertTrue(operation["degraded"])
            self.assertEqual(operation["degraded_error"], "network down")


if __name__ == "__main__":
    unittest.main()
