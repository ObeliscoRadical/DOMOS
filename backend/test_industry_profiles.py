import unittest
import sys
import os

sys.path.insert(0, os.path.dirname(__file__))

from industry_profiles import resolve_industry_profile, INDUSTRY_PROFILES

class TestIndustryProfiles(unittest.TestCase):
    def test_resolve_single_industry_eletricidade(self):
        profile = resolve_industry_profile(["eletricidade"])
        self.assertFalse(profile["is_multi_service"])
        self.assertEqual(profile["display_name"], "Eletricidade")
        self.assertEqual(profile["terms"]["technician_title"], "Eletricista")
        self.assertTrue(len(profile["categories"]) > 0)
        self.assertTrue(len(profile["service_types"]) > 0)
        self.assertIn("RTIEBT", profile["ai_rules"])

    def test_resolve_single_industry_avac(self):
        profile = resolve_industry_profile(["avac"])
        self.assertFalse(profile["is_multi_service"])
        self.assertEqual(profile["display_name"], "AVAC / Climatização")
        self.assertEqual(profile["terms"]["asset_singular"], "Equipamento AVAC")
        self.assertTrue(any("Split" in cat["name"] or any("Split" in i["name"] for i in cat["items"]) for cat in profile["categories"]))

    def test_resolve_multi_service(self):
        profile = resolve_industry_profile(["eletricidade", "cctv", "solar"])
        self.assertTrue(profile["is_multi_service"])
        self.assertEqual(len(profile["active_profiles"]), 3)
        cat_ids = [c["id"] for c in profile["categories"]]
        self.assertEqual(len(cat_ids), len(set(cat_ids)))
        self.assertIn("quadros_protecoes", cat_ids)
        self.assertIn("camaras_cctv", cat_ids)
        self.assertIn("modulos_inversores_solar", cat_ids)
        self.assertEqual(profile["terms"]["service_singular"], "Intervenção Técnica")

    def test_fallback_on_empty(self):
        profile = resolve_industry_profile([])
        self.assertEqual(profile["activities"], ["eletricidade"])
        self.assertEqual(profile["display_name"], "Eletricidade")

    def test_all_8_sectors_exist(self):
        expected = ["eletricidade", "ited", "cctv", "avac", "canalizacao", "solar", "manutencao", "outra"]
        for sector in expected:
            self.assertIn(sector, INDUSTRY_PROFILES)
            self.assertIn("categories", INDUSTRY_PROFILES[sector])
            self.assertIn("service_types", INDUSTRY_PROFILES[sector])
            self.assertIn("terms", INDUSTRY_PROFILES[sector])

if __name__ == "__main__":
    unittest.main()
