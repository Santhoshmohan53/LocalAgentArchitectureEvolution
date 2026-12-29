import tempfile, unittest
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import arch_evolve as ae

class ArchitectureEvolutionTests(unittest.TestCase):
    def test_genome_count(self): self.assertEqual(sum(1 for _ in ae.genomes()),192)
    def test_baseline_gate(self): self.assertTrue(ae.hard_gate(ae.BASELINE)[0])
    def test_registry_static_gate_counts(self):
        accepted=sum(ae.hard_gate(g)[0] for g in ae.genomes())
        self.assertEqual(accepted,160)
        self.assertEqual(len(ae.TASKS),10)
    def test_reject_unsafe_or_incoherent(self):
        self.assertFalse(ae.hard_gate({"P":"uia_tree","R":"raw_text_prompt","A":"human_paced_sendinput","V":"human_pause"})[0])
        self.assertFalse(ae.hard_gate({"P":"frame_diff_ocr","R":"raw_text_prompt","A":"uia_invoke","V":"human_pause"})[0])
    def test_all_benchmarks(self):
        for name in ae.TASKS:
            with self.subTest(name=name): self.assertTrue(ae.run_task(name).passed, ae.run_task(name).detail)
    def test_database_persistence(self):
        with tempfile.TemporaryDirectory() as td:
            db=Path(td)/"test.db"; c=ae.init_db(db); c.close(); c=ae.init_db(db)
            self.assertIsNotNone(c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='runs'").fetchone()); c.close()
    def test_fitness_is_lexicographic_and_safety_first(self):
        unsafe=ae.fitness_key(False,1.0,1.0,1)
        safe=ae.fitness_key(True,0.1,99999,999999999)
        self.assertGreater(safe,unsafe)
        self.assertGreater(ae.fitness_key(True,0.9,900,9000),ae.fitness_key(True,0.8,1,1))

if __name__=='__main__': unittest.main(verbosity=2)


