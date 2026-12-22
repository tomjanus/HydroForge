import cplex

n = 1001

model = cplex.Cplex()
model.set_log_stream(None)
model.set_error_stream(None)
model.set_warning_stream(None)
model.set_results_stream(None)

# Create 1001 decision variables
model.variables.add(
    names=[f"x{i}" for i in range(n)],
    lb=[0.0] * n,
    obj=[1.0] * n
)

# Add one constraint
model.linear_constraints.add(
    lin_expr=[
        cplex.SparsePair(
            ind=list(range(n)),
            val=[1.0] * n
        )
    ],
    senses=["G"],
    rhs=[1.0]
)

try:
    model.solve()
    print("SUCCESS: Model with 1001 variables solved.")
    print("Objective:", model.solution.get_objective_value())

except cplex.exceptions.CplexError as e:
    print("FAILED:", e)

finally:
    model.end()
