"""Prepares the data artifact consumed by CourseLangChain.

    prep.migrate        apply DDL, write schema_meta
    prep.struct         crawler SQLite -> course_struct.db (structured extraction, quality gate)
    prep.load_struct    course_struct.db -> the course_struct schema
    prep.check          verify the database is fit to ship
    prep.release        all of the above for one semester, into releases/<semester>_<time>/
"""
