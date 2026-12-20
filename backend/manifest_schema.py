from typing import Dict, List, Literal, Optional
from pydantic import BaseModel, Field


class ConstraintRule(BaseModel):
    metric: str
    op: Literal["<", "<=", ">", ">=", "=="]
    target: float
    unit: str


class CoupledInterfaces(BaseModel):
    pcb_mounting_holes_mm: List[List[float]] = Field(default_factory=list)
    ecad_to_thermal_heat_load_w: float = 0.0
    emag_to_structural_force_n: float = 0.0
    cfd_to_shell_pressure_pa: float = 0.0


class AssemblyManifest(BaseModel):
    project_name: str
    run_id: str
    parent_run_id: Optional[str] = None
    mutation_summary: str = "Initial baseline design"
    fidelity: Literal["tier1_fast", "tier2_gpu_mesh_study"] = "tier1_fast"
    active_domains: List[str] = Field(
        default_factory=lambda: ["cad", "runout_verify", "ecad", "cfd", "fea", "magnetics"]
    )
    parameters: Dict[str, float]
    coupled_interfaces: CoupledInterfaces = Field(default_factory=CoupledInterfaces)
    constraints: List[ConstraintRule]
